"""Strict adapter for the frozen NIT Lesson Intelligence v1.6.2 + pilot patch.

The engine is deliberately NOT reimplemented here. Install the reviewed engine
under NIT_ENGINE_ROOT. It provides scripts/ingest.py, scripts/verified_coaching.py,
runtime/gateway.py, runtime/judge.py, runtime/reply.py. No engine = ingestion/approval/coaching 503.
"""
import hashlib
import re
import json
import os
from pathlib import Path
import subprocess
import sys
from fastapi import HTTPException

def root():
    # Prefer explicit, version-controlled path; fall back to reviewed vendored code.
    configured=os.getenv("NIT_ENGINE_ROOT","").strip()
    path=(Path(configured).expanduser() if configured
          else Path(__file__).resolve().parents[1]/"nit_engine")
    required=("scripts/ingest.py","scripts/parser_audit.py",
              "scripts/verified_coaching.py","scripts/text_normalization.py",
              "runtime/gateway.py","runtime/judge.py","runtime/reply.py")
    if not all((path/rel).is_file() for rel in required):
        raise HTTPException(503,"Frozen NIT engine is not fully installed")
    return path.resolve()

def _modules():
    p=root()
    if str(p) not in sys.path:sys.path.insert(0,str(p))
    if str(p/"scripts") not in sys.path:sys.path.insert(0,str(p/"scripts"))
    from scripts.verified_coaching import approve, verify, block_digest, load_blocks
    from runtime.gateway import OpenAICompatibleGateway
    return approve,verify,block_digest,load_blocks,OpenAICompatibleGateway

def level_rubric():
    """(judgment policy version, question normalizer) from the category table."""
    _modules()
    from runtime.categories import JUDGE_POLICY_VERSION, normalize
    return JUDGE_POLICY_VERSION,normalize

class JudgeUnavailable(Exception):
    """The remark could not be judged (format error twice, timeout, model error). `code` is a log code only."""

    def __init__(self,code,attempts=0,elapsed_ms=0):
        super().__init__(code)
        self.code=code
        self.attempts=attempts
        self.elapsed_ms=elapsed_ms

def judge_policy_version():
    """Policy string of a recorded judgment: category table + judge prompt version + prompt fingerprint."""
    _modules()
    from runtime.judge import policy_version
    return policy_version()

def judge_question(question,history=(),quote=None,*,gateway=None):
    """Judge one student remark. Returns (decision, observability): the decision to record (category, tier,
    advance, reason, meters) and the call's time and count, which are logged but never recorded.

    The model only names the category; everything else follows from the category table. Raises
    JudgeUnavailable (a code, never the student's words) when no valid category came back.
    """
    _modules()
    from runtime.judge import JudgeFailed, judge, make_gateway
    try:
        gateway=gateway or make_gateway()
        verdict=judge(gateway,question,history,quote)
    except JudgeFailed as exc:
        raise JudgeUnavailable(exc.code,exc.attempts,exc.elapsed_ms) from None
    except Exception:
        # An unconfigured or broken gateway: the turn has no judgment, whatever the reason.
        raise JudgeUnavailable("judge_model_error") from None
    decision={"category":verdict.category,"tier":verdict.level,"advance":verdict.advances,
              "reason":verdict.reason,"meters":verdict.meters}
    return decision,{"ms":verdict.elapsed_ms,"calls":verdict.attempts}

def turn_deadline(seconds):
    """A block inside which every coaching model call (the judgment and the reply) shares one wait of `seconds`."""
    _modules()
    from runtime.gateway import turn_deadline as _turn_deadline
    return _turn_deadline(seconds)

def model_gateway():
    """The configured model gateway, or None when no model is configured.

    Callers must keep a deterministic path for None: a missing model is a
    normal deployment state (guest classes, unconfigured pilots).
    """
    try:
        *_,Gateway=_modules()
        return Gateway()
    except Exception as exc:
        if exc.__class__.__name__=="GatewayFailure" or isinstance(exc,HTTPException):
            return None
        raise

def ingest(source:Path, out:Path):
    p=root()
    out.mkdir(parents=True,exist_ok=False)
    command=[sys.executable,str(p/"scripts"/"ingest.py"),str(source),"--out",str(out),"--parser-mode","adaptive"]
    try:
        run=subprocess.run(command,timeout=180,capture_output=True,text=True,check=False)
    except subprocess.TimeoutExpired:
        raise HTTPException(504,"Document ingestion exceeded deadline")
    if run.returncode!=0 or not (out/"document.json").is_file():
        # Do not expose paths, raw source, or parser trace to remote callers.
        raise HTTPException(422,"Document could not be parsed")
    doc=json.loads((out/"document.json").read_text(encoding="utf-8"))
    if not isinstance(doc.get("pages"),list) or not doc.get("source",{}).get("sha256"):
        raise HTTPException(422,"Invalid canonical document")
    if source.suffix.lower()==".pdf" and doc.get("glyph_repair",{}).get("status")=="repaired":
        live_text_copy(source,out)
    return doc

LIVE_TEXT="live-text.pdf"

def live_text_copy(source:Path, out:Path):
    """Keep a text-repaired copy for the live view, so students select and quote real Hangul.

    Same drawing as the original; only the fonts' text maps differ. Dropped when it would
    push the material past the private storage budget (the view then uses the original).
    """
    _modules()
    from glyph_repair import repair_pdf
    from .private_store import MAX_TOTAL_BYTES
    target=out/LIVE_TEXT
    try:
        if repair_pdf(source,target).get("status")!="repaired":
            target.unlink(missing_ok=True); return None
    except Exception:
        target.unlink(missing_ok=True); return None
    used=sum(p.stat().st_size for p in out.parent.rglob("*") if p.is_file())
    if used>MAX_TOTAL_BYTES*0.8:
        target.unlink(missing_ok=True); return None
    return target

def candidates(out:Path):
    _,_,block_digest,load_blocks,_=_modules()
    from scripts.evidence_gate import is_block_candidate
    doc,blocks=load_blocks(out)
    result=[]
    for page in doc["pages"]:
        for block in page["blocks"]:
            try:
                eligible=(is_block_candidate(page,block,allow_legacy_missing=not doc.get("schema_version"))
                    and block.get("origin") in ("native","native_fallback")
                    and block.get("quality",{}).get("status")=="NATIVE_UNREVIEWED"
                    and block.get("quality",{}).get("eligible_for_coaching",False)
                    and not page.get("parser_selection",{}).get("coaching_hold"))
            except (KeyError,TypeError):
                eligible=False
            if eligible:
                result.append({"page":page["page"],"block_id":block["id"],
                    "block_sha256":block_digest(page["page"],block),
                    "role":block.get("content_role","unknown"),
                    "preview":str(block.get("text") or "")[:320]})
    return result

def approve_material(out:Path, reviewer:str, selection:list[dict]):
    approve,_,_,load_blocks,_=_modules()
    doc,_=load_blocks(out)
    signing=os.getenv("NIT_REVIEW_SIGNING_KEY","")
    if len(signing)<32:raise HTTPException(503,"Approval signing key not configured")
    review={"source_sha256":doc["source"]["sha256"],"reviewer_id":reviewer,
        "items":[{"page":x["page"],"block_id":x["block_id"],"block_sha256":x["block_sha256"],"decision":"approve"} for x in selection]}
    # Approved evidence is signed ONLY after server-authenticated faculty access.
    try:return approve(out,review,reviewer,signing)
    except (ValueError,PermissionError,KeyError) as exc:raise HTTPException(422,"Evidence approval rejected") from exc

class ReplyUnavailable(Exception):
    """The coach could not answer (format or invariant failure twice, timeout, model error). `code` is a log code
    only: never a sentence of the student or of the model."""

    def __init__(self,code,attempts=0,elapsed_ms=0):
        super().__init__(code)
        self.code=code
        self.attempts=attempts
        self.elapsed_ms=elapsed_ms

def reply_policy_version():
    _modules()
    from runtime.reply import policy_version
    return policy_version()

def explicit_source_pages(question):
    """Pages the student names ("p.3", "3쪽", "3페이지", "3슬라이드"), 1-based. A reference to a particular page is
    answered from that page only, never from evidence on another page."""
    return {int(m.group(1) or m.group(2)) for m in re.finditer(
        r'(?<![가-힣A-Za-z0-9])(?:p\.?\s*(\d+)|(?:([1-9]\d*)\s*(?:쪽|페이지|슬라이드)))(?![가-힣A-Za-z0-9])',
        question, re.IGNORECASE)}

def _lesson_evidence(out:Path, question:str, policy:str, teacher_approved:bool, signing:str, student:str):
    """Excerpts of the faculty-signed lesson the reply may rest on. Verified before any model call; no signed
    evidence, or a course policy that denies coaching, raises PermissionError."""
    from verified_coaching import coach as signed_evidence_coach, verify as verify_signed_evidence
    context=signed_evidence_coach(out,question,policy,teacher_approved,signing,student)
    items=context['evidence']
    cited=explicit_source_pages(question)
    if not items:
        # Korean postpositions change lexical endings: recheck only the same signed pool with a conservative prefix match.
        def roots(text):
            return {t[:min(6,len(t))] for t in re.findall(r'[가-힣A-Za-z0-9]{4,}',text.lower())}
        wanted=roots(question)
        items=[ev for ev in verify_signed_evidence(out,signing) if wanted.intersection(roots(ev['text']))][:5]
    if cited:
        # A page the student names is answered from that page only; if it has no approved text, from none.
        items=[item for item in items if int(item['page']) in cited]
    return items

def coach_question(out:Path, student:str, question:str, policy:str, teacher_approved:bool, *, use_model=True, objective=None, history=None,
                   anchor=None, judgment=None, spent_ms=0):
    """The coach's reply to one remark (rebuild stage 3a): three slots written by the model from the judgment that
    was already made. Raises ReplyUnavailable when no reply came."""
    _modules()
    from runtime import reply as reply_module
    from runtime.gateway import GatewayFailure
    signing=os.getenv("NIT_REVIEW_SIGNING_KEY","")
    if not use_model:raise ReplyUnavailable("reply_no_model")
    if len(signing)<32:raise HTTPException(503,"Approval verification key not configured")
    try:
        items=_lesson_evidence(out,question,policy,teacher_approved,signing,student)
        history=history or {}
        try:
            gateway=reply_module.make_gateway()
        except GatewayFailure as exc:
            raise HTTPException(503,"Model provider is not configured") from exc
        if gateway.ceiling:
            # The judgment and the reply share one waiting ceiling for the turn (spec 5.1, assumed); turn_deadline()
            # in the caller is the hard stop, this keeps a lone caller's reply inside what the judgment left.
            gateway.ceiling=max(8,gateway.ceiling-int(spent_ms or 0)//1000)
        evidence=[{"page":int(item["page"]),"text":str(item["text"])} for item in items]
        made=reply_module.reply(gateway,question,judgment=judgment,turns=history.get("turns") or [],evidence=evidence,
                                quote=anchor if anchor and anchor.get("quote") else None,
                                objective=(objective or {}).get("objective"),lack_streak=history.get("lack_streak") or 0)
    except PermissionError as exc:raise HTTPException(409,"No usable faculty-signed evidence or course policy denies coaching") from exc
    except ValueError as exc:raise HTTPException(422,"Invalid question") from exc
    except reply_module.ReplyFailed as exc:raise ReplyUnavailable(exc.code,exc.attempts,exc.elapsed_ms) from None
    pages=sorted({e["page"] for e in evidence})
    return {"mode":"MODEL_VALIDATED","reply":{"gist":made.gist,"answer":made.answer,"follow_up":made.follow_up},
            "evidence_refs":[{"page":p} for p in pages],"evidence_mode":"matched" if evidence else "none",
            "soft_flags":made.soft_flags,"path":"model_retry" if made.regenerated else "model",
            "model_observability":{"ms":made.elapsed_ms,"calls":made.attempts,"model":made.model}}


def signed_evidence(out:Path):
    """Faculty-signed evidence items ({page, block_id, text}); empty when none verify."""
    _,verify,*_=_modules()
    signing=os.getenv("NIT_REVIEW_SIGNING_KEY","")
    if len(signing)<32:raise HTTPException(503,"Approval verification key not configured")
    try:return verify(out,signing)
    except (PermissionError,ValueError,FileNotFoundError,KeyError):return []

def evidence_fingerprint(out:Path):
    """Digest of the faculty-signed evidence set; a re-approval changes it."""
    _,verify,*_=_modules()
    signing=os.getenv("NIT_REVIEW_SIGNING_KEY","")
    try:items=verify(out,signing) if len(signing)>=32 else []
    except (PermissionError,ValueError,FileNotFoundError,KeyError):items=[]
    ids=sorted(f"{int(i['page'])}:{i['block_id']}" for i in items)
    return hashlib.sha256("|".join(ids).encode()).hexdigest()[:32]

def verified_count(out:Path):
    _,verify,*_=_modules()
    signing=os.getenv("NIT_REVIEW_SIGNING_KEY","")
    if len(signing)<32:raise HTTPException(503,"Approval verification key not configured")
    try:return len(verify(out,signing))
    except (PermissionError,ValueError,FileNotFoundError,KeyError):
        return 0
