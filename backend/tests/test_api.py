"""Pilot backend authorization and workflow tests (frozen engine mocked only)."""
import hashlib
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

TEMP=tempfile.TemporaryDirectory(prefix="learningx-tests-")
os.environ["DATABASE_URL"]="sqlite:///"+str(Path(TEMP.name)/"test.sqlite3")
os.environ["NIT_JWT_SECRET"]="test-only-signing-key-12345678901234567890"
os.environ["NIT_STORAGE_DIR"]=str(Path(TEMP.name)/"private")

from fastapi.testclient import TestClient
from learningx.api import app
try:
    from judge_stub import model_judges  # noqa: F401  (also installs the offline default judgment for the tests)
except ImportError:  # run as tests.test_x (CI)
    from tests.judge_stub import model_judges  # noqa: F401
from learningx.storage import SessionLocal, User, Material
from learningx.security import issue_token
from learningx import engine_adapter as nit

class BackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client=TestClient(app)
        cls.client.__enter__()
        with SessionLocal() as db:
            cls.faculty=User(email="faculty@test.local",role="faculty")
            cls.student=User(email="student@test.local",role="student")
            cls.other=User(email="other@test.local",role="student")
            db.add_all([cls.faculty,cls.student,cls.other])
            db.commit()
            cls.faculty_id=cls.faculty.id
            cls.student_id=cls.student.id
            cls.other_id=cls.other.id
        cls.tf=issue_token(cls.faculty_id)
        cls.ts=issue_token(cls.student_id)
        cls.to=issue_token(cls.other_id)

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None,None,None)

    def req(self,method,path,token=None,**kwargs):
        headers={"Authorization":"Bearer "+token} if token else {}
        return self.client.request(method,path,headers=headers,**kwargs)

    def test_01_auth_and_course_acl(self):
        self.assertEqual(self.req("GET","/health").status_code,200)
        self.assertEqual(self.req("POST","/v1/courses",json={"title":"Test Course"}).status_code,401)
        self.assertEqual(self.req("POST","/v1/courses",self.ts,json={"title":"Test Course"}).status_code,403)
        r=self.req("POST","/v1/courses",self.tf,json={"title":"Pilot Communications","policy":"RESTRICTED_HINT_ONLY"})
        self.assertEqual(r.status_code,201,r.text)
        self.__class__.course_id=r.json()["id"]
        self.assertEqual(self.req("POST",f"/v1/courses/{self.course_id}/members",self.ts,
            json={"user_id":self.other_id}).status_code,403)
        self.assertEqual(self.req("POST",f"/v1/courses/{self.course_id}/members",self.tf,
            json={"user_id":self.student_id}).status_code,201)

    def test_02_material_review_and_student_cannot_approve(self):
        cid=self.course_id
        def fake_ingest(path,out):
            out.mkdir()
            (out/"document.json").write_text("{}",encoding="utf8")
            return {"source":{"sha256":hashlib.sha256(path.read_bytes()).hexdigest()},"pages":[{"page":1}]}
        with patch.object(nit,"ingest",side_effect=fake_ingest):
            r=self.req("POST",f"/v1/courses/{cid}/materials",self.tf,
                files={"file":("lesson.pdf",b"%PDF-1.7\nTEST", "application/pdf")})
        self.assertEqual(r.status_code,201,r.text)
        self.__class__.material_id=r.json()["id"]
        self.assertEqual(self.req("GET",f"/v1/materials/{self.material_id}/candidates",self.ts).status_code,403)
        with patch.object(nit,"candidates",return_value=[{"page":1,"block_id":"b1","block_sha256":"a"*64}]),patch.object(nit,"verified_count",return_value=0):
            r=self.req("GET",f"/v1/materials/{self.material_id}/candidates",self.tf)
            self.assertEqual(r.status_code,200)
        data={"items":[{"page":1,"block_id":"b1","block_sha256":"a"*64}]}
        self.assertEqual(self.req("POST",f"/v1/materials/{self.material_id}/approve",self.ts,json=data).status_code,403)
        with patch.object(nit,"approve_material",return_value={"approved":1}):
            r=self.req("POST",f"/v1/materials/{self.material_id}/approve",self.tf,json=data)
            self.assertEqual(r.status_code,200)

    def test_03_coach_ownership_and_revision(self):
        cid=self.course_id;mid=self.material_id
        payload={"material_id":mid,"question":"커뮤니케이션 정의의 전제를 어떻게 확인할까요?"}
        self.assertEqual(self.req("POST",f"/v1/courses/{cid}/questions",self.to,json=payload).status_code,403)
        self.assertEqual(self.req("POST",f"/v1/courses/{cid}/questions",self.tf,json=payload).status_code,403)
        with patch.object(nit,"coach_question",return_value={"mode":"DETERMINISTIC_FALLBACK",
            "evidence_refs":[],"follow_up_question":"다른 기준은 무엇일까요?"}) as mock:
            r=self.req("POST",f"/v1/courses/{cid}/questions",self.ts,json=payload)
            self.assertEqual(r.status_code,201,r.text)
            self.assertEqual(mock.call_count,1)
        qid=r.json()["question_id"]
        self.assertEqual(self.req("POST",f"/v1/questions/{qid}/revisions",self.to,
            json={"text":"수정 질문입니다. 비교할 기준은 무엇인가요?"}).status_code,403)
        self.assertEqual(self.req("POST",f"/v1/questions/{qid}/revisions",self.ts,
            json={"text":"수정 질문입니다. 비교할 기준은 무엇인가요?"}).status_code,201)
        self.assertEqual(len(self.req("GET",f"/v1/courses/{cid}/questions/mine",self.to).json().get("items",[])),0)
        self.assertEqual(len(self.req("GET",f"/v1/courses/{cid}/questions/mine",self.ts).json()["items"][0]["revisions"]),1)

    def test_04_engine_missing_fails_closed(self):
        with patch.dict(os.environ,{"NIT_ENGINE_ROOT":"/nonexistent/learningx-engine"}):
            with self.assertRaises(Exception) as x:nit.root()
            self.assertEqual(x.exception.status_code,503)

    def test_05_invalid_token_and_upload(self):
        self.assertEqual(self.req("GET",f"/v1/courses/{self.course_id}/questions/mine","not-a-token").status_code,401)
        r=self.req("POST",f"/v1/courses/{self.course_id}/materials",self.tf,
            files={"file":("../bad.pdf",b"not a pdf","application/pdf")})
        self.assertEqual(r.status_code,422)
        r=self.req("POST",f"/v1/courses/{self.course_id}/materials",self.tf,
            files={"file":("bad.exe",b"malicious","application/octet-stream")})
        self.assertEqual(r.status_code,415)

    def test_06_course_listing_does_not_leak_membership(self):
        cid=self.course_id
        r=self.req("GET","/v1/courses/mine",self.ts)
        self.assertEqual(r.status_code,200)
        self.assertIn(cid,[item["id"] for item in r.json()["items"]])
        r=self.req("GET","/v1/courses/mine",self.to)
        self.assertNotIn(cid,[item["id"] for item in r.json()["items"]])
        self.assertEqual(self.req("GET",f"/v1/courses/{cid}/materials",self.to).status_code,403)

    def test_07_forged_token_and_evidence_boundary(self):
        import jwt
        from datetime import datetime,timedelta,timezone
        forged=jwt.encode({"sub":self.student_id,"aud":"learningx","iss":"learningx-server",
            "iat":datetime.now(timezone.utc),"exp":datetime.now(timezone.utc)+timedelta(minutes=1)},
            "attacker-secret-at-least-32-characters-long",algorithm="HS256")
        self.assertEqual(self.req("GET","/v1/courses/mine",forged).status_code,401)
        with patch.object(nit,"coach_question",side_effect=Exception("must not call")) as mock:
            r=self.req("POST",f"/v1/courses/{self.course_id}/questions",self.to,
                json={"material_id":self.material_id,"question":"다른 학생 질문을 조회하겠습니다."})
            self.assertEqual(r.status_code,403)
            mock.assert_not_called()

    def test_08_neon_readiness_endpoint(self):
        r=self.req("GET","/health/db")
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["database"],"connected")

    def test_09_render_free_does_not_accept_ephemeral_lesson_uploads(self):
        with patch.dict(os.environ,{"RENDER_SERVICE_ID":"srv_test",
            "NIT_STORAGE_DIR":"/tmp/learningx-lessons"}):
            r=self.req("POST",f"/v1/courses/{self.course_id}/materials",self.tf,
                files={"file":("lesson.pdf",b"%PDF-1.7\\nTEST","application/pdf")})
        self.assertEqual(r.status_code,503,r.text)
        self.assertIn("Durable document storage",r.json()["detail"])

    def test_10_vercel_redirects_legacy_uploads_to_direct_storage(self):
        cid=self.course_id
        with patch.dict(os.environ,{"NIT_SERVERLESS_RUNTIME":"1"}):
            with patch.object(nit,"ingest",side_effect=AssertionError("never inline")) as mock:
                r=self.req("POST",f"/v1/courses/{cid}/materials",self.tf,
                    files={"file":("lesson.pdf",b"%PDF-1.7\nTest", "application/pdf")})
                self.assertEqual(r.status_code,410,r.text)
                self.assertIn("/uploads/initiate",r.json()["detail"])
                mock.assert_not_called()

    def test_11_vercel_still_checks_course_acl_before_upload_guard(self):
        cid=self.course_id
        with patch.dict(os.environ,{"NIT_SERVERLESS_RUNTIME":"1"}):
            r=self.req("POST",f"/v1/courses/{cid}/materials",self.to,
                files={"file":("lesson.pdf",b"%PDF-1.7\nTest","application/pdf")})
            self.assertEqual(r.status_code,403,r.text)

    def test_12_direct_upload_enqueue_worker_then_approve_and_coach(self):
        from learningx import private_store
        from learningx.private_store import PrivateArtifactStore
        from test_store import FakeS3
        env={"NIT_SERVERLESS_RUNTIME":"1",
            "AWS_ACCESS_KEY_ID":"local-test-key",
            "AWS_SECRET_ACCESS_KEY":"local-test-secret",
            "AWS_ENDPOINT_URL_S3":"https://test.neon.invalid",
            "AWS_REGION":"ap-southeast-1",
            "NIT_STORAGE_BUCKET":"learningx-private-lessons",
            "NIT_WORKER_SECRET":"workers-can-run-only-with-this-secret-123",
            "NIT_QUEUE_ENABLED":"1"}
        fake=FakeS3()
        store=PrivateArtifactStore.__new__(PrivateArtifactStore)
        store.bucket="learningx-private-lessons"
        store.client=fake
        payload=b"%PDF-1.7\nConfidential"
        def ingest(source,out):
            out.mkdir(parents=True)
            doc={"source":{"sha256":hashlib.sha256(source.read_bytes()).hexdigest()},
                 "pages":[{"page":1,"blocks":[]}],
                 "media_coverage":{"audio_status":"NOT_APPLICABLE_PDF"}}
            (out/"document.json").write_text(json.dumps(doc),encoding="utf8")
            return doc
        def sign(out,reviewer,selected):
            (out/"approved_evidence.json").write_text('{"signature":"faculty"}',encoding="utf8")
            return {"approved":len(selected)}
        def verify(out):
            return 1 if (out/"approved_evidence.json").is_file() else 0
        def coach(out,student,question,policy,teacher_approved):
            self.assertTrue((out/"approved_evidence.json").is_file())
            return {"mode":"COACHED","follow_up_question":"비교 기준을 어떻게 정의할까요?","evidence_refs":[]}
        from unittest.mock import AsyncMock
        from learningx import ingest_queue
        with patch.dict(os.environ,env), \
             patch.object(ingest_queue,"_dispatch_job",new_callable=AsyncMock) as dispatch, \
             patch.object(private_store,"PrivateArtifactStore",return_value=store), \
             patch.object(nit,"ingest",side_effect=ingest), \
             patch.object(nit,"verified_count",side_effect=verify), \
             patch.object(nit,"approve_material",side_effect=sign), \
             patch.object(nit,"coach_question",side_effect=coach), \
             patch.object(nit,"candidates",return_value=[{"page":1,"block_id":"b1","block_sha256":"a"*64}]):
            cid=self.course_id
            request={"filename":"private.pdf","size_bytes":len(payload)}
            forbidden=self.req("POST",f"/v1/courses/{cid}/uploads/initiate",self.to,json=request)
            self.assertEqual(forbidden.status_code,403,forbidden.text)
            init=self.req("POST",f"/v1/courses/{cid}/uploads/initiate",self.tf,json=request)
            self.assertEqual(init.status_code,201,init.text)
            response=init.json()
            self.assertTrue(response["upload_url"].startswith("https://"))
            upload_id=response["upload_id"]
            key=f"incoming/{cid}/{upload_id}/source.pdf"
            fake.put_object(Bucket=store.bucket,Key=key,Body=payload,ContentType="application/pdf")
            queued=self.req("POST",f"/v1/courses/{cid}/uploads/{upload_id}/complete",self.tf)
            self.assertEqual(queued.status_code,202,queued.text)
            self.assertEqual(queued.json()["status"],"QUEUED")
            self.assertEqual(self.req("GET",f"/v1/courses/{cid}/uploads/{upload_id}",self.to).status_code,403)
            self.assertEqual(self.req("POST","/v1/internal/ingest/process").status_code,401)
            worker=self.req("POST","/v1/internal/ingest/process",env["NIT_WORKER_SECRET"])
            self.assertEqual(worker.status_code,200,worker.text)
            self.assertEqual(worker.json()["result"],"READY")
            completed=self.req("GET",f"/v1/courses/{cid}/uploads/{upload_id}",self.tf)
            self.assertEqual(completed.json()["status"],"READY")
            self.assertEqual(completed.json()["analysis_coverage"]["audio_status"],"NOT_APPLICABLE_PDF")
            with SessionLocal() as db:
                record=db.get(Material,upload_id)
                self.assertTrue(record.out_dir.startswith("s3://learningx-private-lessons/"))
            self.assertEqual(self.req("GET",f"/v1/materials/{upload_id}/candidates",self.ts).status_code,403)
            candidate=self.req("GET",f"/v1/materials/{upload_id}/candidates",self.tf)
            self.assertEqual(candidate.status_code,200,candidate.text)
            approved=self.req("POST",f"/v1/materials/{upload_id}/approve",self.tf,
                json={"items":[{"page":1,"block_id":"b1","block_sha256":"a"*64}]})
            self.assertEqual(approved.status_code,200,approved.text)
            result=self.req("POST",f"/v1/courses/{cid}/questions",self.ts,
                json={"material_id":upload_id,"question":"어떤 이론적 기준을 비교할 수 있나요?"})
            self.assertEqual(result.status_code,201,result.text)
            self.assertEqual(result.json()["coaching"]["mode"],"COACHED")

    def test_13_narrated_pptx_requires_faculty_acknowledgment(self):
        from learningx import private_store
        with tempfile.TemporaryDirectory(prefix="learningx-audio-") as temp:
            folder=Path(temp)
            (folder/"document.json").write_text(json.dumps({
                "source":{"type":"pptx","sha256":"f"*64},
                "media_coverage":{"audio_status":"NOT_ANALYZED",
                                  "embedded_audio_assets":1},
                "pages":[]}),encoding="utf8")
            with SessionLocal() as db:
                material=Material(course_id=self.course_id,filename="lecture.pptx",
                    sha256="f"*64,out_dir=str(folder),ingested_by=self.faculty_id)
                db.add(material);db.commit()
                mid=material.id
            payload={"items":[{"page":1,"block_id":"b1","block_sha256":"a"*64}]}
            with patch.object(nit,"approve_material",return_value={"approved":1}) as sign, \
                 patch.object(private_store,"persist_approval",return_value=None):
                blocked=self.req("POST",f"/v1/materials/{mid}/approve",self.tf,json=payload)
                self.assertEqual(blocked.status_code,409,blocked.text)
                sign.assert_not_called()
                payload["acknowledge_unprocessed_media"]=True
                allowed=self.req("POST",f"/v1/materials/{mid}/approve",self.tf,json=payload)
                self.assertEqual(allowed.status_code,200,allowed.text)
                sign.assert_called_once()
