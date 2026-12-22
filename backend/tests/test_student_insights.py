"""The student's own analysis: the depth tag, patterns, build-up, good points and gaps, next-class actions.

Pure rules over the walked ride (no database, no model): the same categories always give the same words.
"""
import unittest

from learningx import question_categories as qc
from learningx import student_insights as si


def ride(categories):
    return qc.walk(categories)


def analyse(categories, groups=None):
    walked = ride(categories)
    texts = [f"질문 문장 {i + 1}" for i in range(len(categories))]
    spans = groups if groups is not None else [(0, len(categories))]
    return si.build(walked["turns"], texts, spans, walked)


def codes(items, key="code"):
    return [item[key] for item in items]


class DepthTagTests(unittest.TestCase):
    def tag(self, categories):
        change, level = si.change_of(ride(categories)["turns"])
        return change, level, si.change_label(change, level)

    def test_deep_question_kept_deep_is_the_only_one_that_says_it_kept_the_depth(self):
        self.assertEqual(self.tag(["judgmental", "expectational"]), ("same", "deep", "깊이를 지켰어요"))

    def test_a_question_sent_once_has_no_change_to_claim(self):
        self.assertEqual(self.tag(["causal_antecedent"]), ("single", "mid", None))
        self.assertEqual(self.tag(["definition"]), ("single", "shallow", None))

    def test_staying_a_plain_check_is_not_praised_as_kept_depth(self):
        change, level, label = self.tag(["definition", "quantification"])
        self.assertEqual((change, level), ("same", "shallow"))
        self.assertNotIn("깊이를 지켰", label)
        self.assertEqual(label, "아직 확인하는 질문이에요")

    def test_same_middle_depth_is_polishing_not_keeping_depth(self):
        self.assertEqual(self.tag(["comparison", "example"])[2], "같은 깊이에서 다듬었어요")

    def test_deeper_and_narrower(self):
        self.assertEqual(self.tag(["definition", "causal_antecedent", "judgmental"])[2], "더 깊어졌어요")
        self.assertEqual(self.tag(["judgmental", "definition"])[2], "범위를 좁혔어요")

    def test_ending_on_something_that_is_not_a_question_claims_no_depth(self):
        self.assertEqual(self.tag(["judgmental", "assertion"]), ("unknown", None, None))
        self.assertEqual(self.tag(["assertion", "request"]), ("unknown", None, None))

    def test_a_detour_into_depth_is_neither_kept_nor_stayed(self):
        turns = ride(["definition", "judgmental", "verification"])["turns"]
        change, level = si.change_of(turns)
        self.assertEqual((change, level), ("same", "shallow"))
        label = si.change_label(change, level, si.peak_of(turns))
        self.assertEqual(label, "중간에 깊어졌다 돌아왔어요")
        self.assertIn("중간에는 더 깊이", si.growth_message(change, level, si.peak_of(turns)))

    def test_growth_message_matches_the_tag(self):
        self.assertIn("그 깊이를 지켰", si.growth_message("same", "deep"))
        self.assertNotIn("깊이를 지키", si.growth_message("same", "shallow"))
        self.assertNotIn("다듬", si.growth_message("single", "mid"))


class PatternTests(unittest.TestCase):
    def test_too_few_questions_read_no_habit(self):
        out = analyse(["definition", "comparison"])
        self.assertEqual(codes(out["patterns"]), ["few"])
        self.assertTrue(out["sample"]["small"])

    def test_mostly_checking_questions(self):
        out = analyse(["definition", "verification", "quantification", "comparison"])
        self.assertIn("mostly_shallow", codes(out["patterns"]))
        detail = next(p["detail"] for p in out["patterns"] if p["code"] == "mostly_shallow")
        self.assertIn("4개 중 3개", detail)

    def test_climbing_questions(self):
        out = analyse(["definition", "comparison", "causal_antecedent", "judgmental"])
        self.assertEqual(out["buildup"]["trend"], "rising")
        self.assertEqual(out["patterns"][0]["code"], "rising")
        self.assertEqual(out["buildup"]["first_deep_turn"], 4)

    def test_falling_questions(self):
        out = analyse(["judgmental", "causal_antecedent", "definition", "verification"])
        self.assertEqual(out["buildup"]["trend"], "falling")
        self.assertIn("falling", codes(out["patterns"]))

    def test_one_kind_repeated(self):
        out = analyse(["definition"] * 4 + ["comparison"])
        self.assertIn("one_kind", codes(out["patterns"]))

    def test_a_thought_said_and_then_asked_about(self):
        out = analyse(["assertion", "causal_antecedent", "assertion", "expectational", "definition"])
        self.assertIn("thinks_first", codes(out["patterns"]))

    def test_a_thought_said_and_dropped(self):
        out = analyse(["assertion", "request", "assertion", "assertion", "definition", "comparison", "example"])
        self.assertIn("says_and_stops", codes(out["patterns"]))

    def test_at_most_four_patterns(self):
        out = analyse(["assertion", "definition", "assertion", "request", "request", "definition", "definition",
                       "definition", "verification"])
        self.assertLessEqual(len(out["patterns"]), 4)

    def test_buildup_bars_cover_every_turn_and_non_questions_are_flat(self):
        out = analyse(["definition", "assertion", "causal_antecedent"])
        steps = out["buildup"]["steps"]
        self.assertEqual([s["level"] for s in steps], ["shallow", None, "mid"])
        self.assertEqual([s["turn"] for s in steps], [1, 2, 3])


class ReviewTests(unittest.TestCase):
    def test_strengths_quote_the_students_own_words_and_name_a_principle(self):
        out = analyse(["definition", "assertion", "causal_antecedent", "expectational"])
        strengths = out["review"]["strengths"]
        principles = {s["principle"] for s in strengths}
        self.assertTrue({"키워 가기", "이해를 넘어서기", "내 생각에서 출발하기"} <= principles)
        grew = next(s for s in strengths if s["title"].startswith("처음 질문에서"))
        self.assertEqual(grew["quote"], "질문 문장 4")
        self.assertTrue(all(len(s["quote"] or "") <= si.QUOTE_CHARS for s in strengths))

    def test_nothing_to_praise_and_gaps_that_say_why(self):
        out = analyse(["definition", "quantification"], groups=[(0, 2)])
        self.assertEqual(out["review"]["strengths"], [])
        titles = [g["title"] for g in out["review"]["gaps"]]
        self.assertIn("고쳐 썼지만 같은 확인 질문에 머물렀어요", titles)
        self.assertIn("뜻을 확인하는 질문에서 더 나아가지 못했어요", titles)
        self.assertTrue(all(g["why"] for g in out["review"]["gaps"]))

    def test_gap_for_a_thought_said_and_not_asked_about_quotes_it(self):
        out = analyse(["assertion", "request", "definition", "comparison"])
        gap = next(g for g in out["review"]["gaps"] if g["principle"] == "내 생각에서 출발하기")
        self.assertEqual((gap["quote"], gap["turn"]), ("질문 문장 1", 1))

    def test_many_non_question_turns_are_a_gap_with_the_commonest_one_named(self):
        out = analyse(["request", "request", "off_topic", "definition", "comparison"])
        gap = next(g for g in out["review"]["gaps"] if g["principle"] == "질문으로 묻기")
        self.assertIn("5번 중 3번", gap["detail"])
        self.assertIn("요청", gap["detail"])

    def test_a_clean_climb_has_no_made_up_gap(self):
        out = analyse(["definition", "causal_antecedent", "expectational", "judgmental", "interpretation"],
                      groups=[(0, 5)])
        self.assertEqual(out["review"]["gaps"], [])

    def test_variety_is_a_strength_and_one_kind_a_gap(self):
        wide = analyse(["definition", "comparison", "example", "causal_antecedent", "judgmental"])
        self.assertIn("다양하게 묻기", {s["principle"] for s in wide["review"]["strengths"]})
        narrow = analyse(["comparison"] * 5)
        self.assertIn("다양하게 묻기", {g["principle"] for g in narrow["review"]["gaps"]})


class ActionTests(unittest.TestCase):
    def test_checking_questions_get_a_why_to_add_with_a_frame_from_an_unused_kind(self):
        out = analyse(["definition", "verification", "quantification", "definition"])
        first = out["actions"][0]
        self.assertEqual(first["code"], "add_why")
        self.assertEqual(first["kind"], "원인")
        self.assertEqual(first["frame"], si.CATEGORY_FRAME["causal_antecedent"])

    def test_the_suggested_kind_is_one_the_student_has_not_used(self):
        out = analyse(["causal_antecedent", "definition", "definition", "verification", "definition"])
        action = out["actions"][0]
        self.assertEqual(action["code"], "add_why")
        self.assertNotEqual(action["kind"], "원인")

    def test_repeating_one_kind_points_one_level_up(self):
        out = analyse(["comparison"] * 5)
        action = next(a for a in out["actions"] if a["code"] == "new_kind")
        self.assertIn(action["kind"], {qc.label_of(k) for k in si.NEXT_KINDS["deep"]})

    def test_a_thought_dropped_gets_the_idea_then_ask_action(self):
        out = analyse(["assertion", "request", "assertion", "comparison", "definition"])
        self.assertIn("idea_then_ask", codes(out["actions"]))

    def test_always_one_to_three_actions_and_none_without_a_how(self):
        for categories in (["definition"], ["judgmental"] * 6, ["assertion", "request"] * 4,
                           ["definition", "comparison", "judgmental", "example", "expectational"]):
            out = analyse(categories)
            self.assertTrue(1 <= len(out["actions"]) <= 3, categories)
            self.assertTrue(all(a["how"] and a["moment"] and a["title"] for a in out["actions"]))

    def test_an_already_deep_student_is_stretched_not_corrected(self):
        out = analyse(["judgmental", "interpretation", "expectational", "judgmental"])
        self.assertEqual(out["actions"][0]["code"], "stretch")

    def test_no_turns_no_analysis(self):
        self.assertIsNone(si.build([], [], [], ride([])))

    def test_copy_stays_about_the_student_alone(self):
        out = analyse(["definition", "assertion", "definition", "request", "definition"])
        text = repr(out)
        for word in ("다른 학생", "친구", "평균", "반 전체", "순위"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
