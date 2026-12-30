"""A research-only model (ActionMesh V2, Meta's FAIR Noncommercial Research License): its reviewed
profile, the words people are shown, and the rule that nothing made from it is ever recorded
under a softer class."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "viewer")]

from image_to_3dlab import moves, provenance
from image_to_3dlab.provenance import LICENSES, RESEARCH_ONLY, validate_run_policy

PROFILE = LICENSES["actionmesh-v2"]
RESEARCH = {"name": PROFILE.license_name, "classification": RESEARCH_ONLY, "conditions": list(PROFILE.conditions)}
CLEAR = {"name": "MIT", "classification": "commercial-clear", "conditions": ["a"]}


def test_actionmesh_is_reviewed_as_research_only_and_quotes_the_limit_on_what_it_makes():
    assert PROFILE.classification == "research-only" and PROFILE.folder == "research_only"
    assert "FAIR Noncommercial Research License" in PROFILE.license_name
    assert PROFILE.license_url.startswith("https://github.com/facebookresearch/ActionMeshV2/blob/")
    said = " ".join(PROFILE.conditions)
    # clause 1.b.i, word for word: the outputs are limited, not only running the model
    assert ('"You will not use the Research Materials or any outputs or results of the Research Materials in '
            'connection with any commercial uses or for any uses other than Noncommercial Research Uses"') in said
    assert provenance.ACTIONMESH_USE_LIMIT in PROFILE.conditions
    assert "vanch007/ActionMeshV2-MLX-bf16" in PROFILE.models and "facebook/ActionMeshV2" in PROFILE.models


def test_the_words_are_plain_and_say_what_is_not_allowed():
    words = provenance.ACTIONMESH_USE_LIMIT
    assert words == ("Research and learning use only, never for money. Meta's licence does not let you sell this, "
                     "or use it in a game you make money from.")
    assert provenance.use_limit(RESEARCH_ONLY) == words.replace("Meta's licence", "Its licence")
    for softer in ("commercial-clear", "commercial-conditional", "territory-restricted", "unverified", None):
        assert provenance.use_limit(softer) is None


def test_a_record_s_own_words_win_and_a_bare_class_still_gets_some():
    record = {"license": {"name": "X", "use_limit": "Only on Tuesdays."}, "output": {"classification": RESEARCH_ONLY}}
    assert provenance.record_use_limit(record) == "Only on Tuesdays."
    assert provenance.record_use_limit({"classification": RESEARCH_ONLY}) == provenance.use_limit(RESEARCH_ONLY)
    assert provenance.record_use_limit({"output": {"classification": "commercial-clear"}}) is None
    assert provenance.record_use_limit(None) is None and provenance.record_use_limit({"output": "a/path.png"}) is None


def test_the_run_gate_takes_it_only_for_a_private_showcase():
    ok = validate_run_policy("actionmesh-v2", "showcase", "private", allow_conditional=True,
                             model_identity="vanch007/ActionMeshV2-MLX-bf16")
    assert ok is PROFILE
    for use, where in (("game", "private"), ("showcase", "public"), ("game", "worldwide")):
        with pytest.raises(ValueError, match="research-only"):
            validate_run_policy("actionmesh-v2", use, where, allow_conditional=True,
                                model_identity="vanch007/ActionMeshV2-MLX-bf16")
    with pytest.raises(ValueError, match="commercial_intent"):
        validate_run_policy("actionmesh-v2", "showcase", "private", allow_conditional=True, commercial_intent=True)


def test_the_gate_no_longer_says_the_outputs_are_the_users():
    import inspect
    source = inspect.getsource(validate_run_policy)
    assert "outputs are the user's" not in source and "what it makes" in source


@pytest.mark.parametrize("classes, becomes", [
    (["commercial-clear"], "commercial-clear"),
    (["commercial-clear", "commercial-clear"], "commercial-clear"),
    (["commercial-clear", "commercial-conditional"], "unverified"),      # the rule there always was
    ([RESEARCH_ONLY], RESEARCH_ONLY),
    ([RESEARCH_ONLY, "commercial-clear"], RESEARCH_ONLY),                # never washed
    (["commercial-conditional", RESEARCH_ONLY, "territory-restricted"], RESEARCH_ONLY),
    ([RESEARCH_ONLY, "unverified"], RESEARCH_ONLY),
    ([RESEARCH_ONLY, None], RESEARCH_ONLY),
    ([None], "unverified"), ([], "unverified"),
])
def test_mixing_classes_keeps_research_only_whatever_it_meets(classes, becomes):
    assert provenance.mixed_class(classes) == becomes


def _files(tmp_path):
    source, made, part = tmp_path / "animated.glb", tmp_path / "saved.fbx", tmp_path / "prop.glb"
    for file in (source, made, part):
        file.write_bytes(file.name.encode())
    record = {"license": {"name": PROFILE.license_name, "conditions": list(PROFILE.conditions),
                          "use_limit": provenance.ACTIONMESH_USE_LIMIT},
              "output": {"classification": RESEARCH_ONLY}}
    source.with_suffix(".provenance.json").write_text(json.dumps(record))
    return source, made, part


def test_saving_it_as_another_file_keeps_the_class_and_the_words(tmp_path):
    source, made, _ = _files(tmp_path)
    record = json.loads(provenance.write_derived_sidecar(source, made, operation="export").read_text())
    assert record["output"]["classification"] == RESEARCH_ONLY
    assert record["license"]["use_limit"] == provenance.ACTIONMESH_USE_LIMIT
    assert provenance.record_use_limit(record) == provenance.ACTIONMESH_USE_LIMIT


def test_putting_it_together_with_a_freer_model_stays_research_only(tmp_path):
    source, made, part = _files(tmp_path)
    clear = {"license": dict(CLEAR), "output": {"classification": "commercial-clear"}}
    for first, others in ((source, [clear]), (part, [json.loads(source.with_suffix(".provenance.json").read_text())])):
        if first is part:
            part.with_suffix(".provenance.json").write_text(json.dumps(clear))
        record = json.loads(provenance.write_derived_sidecar(first, made, operation="combine",
                                                             component_records=others).read_text())
        assert record["output"]["classification"] == RESEARCH_ONLY
        assert record["license"]["use_limit"] == provenance.ACTIONMESH_USE_LIMIT
        assert provenance.ACTIONMESH_OUTPUT_LIMIT in record["license"]["conditions"]
        assert record["license"].get("verified") is not False     # research-only is a known class, not "not checked"


def test_a_part_nobody_checked_does_not_soften_it_but_is_still_said(tmp_path):
    source, made, _ = _files(tmp_path)
    record = json.loads(provenance.write_derived_sidecar(source, made, operation="combine",
                                                         component_records=[{"source": "mine.glb"}]).read_text())
    assert record["output"]["classification"] == RESEARCH_ONLY and record["license"]["verified"] is False


def test_a_move_played_on_it_or_joined_with_it_stays_research_only():
    rig = {"license": {"name": PROFILE.license_name}, "classification": RESEARCH_ONLY}
    for move in (moves.stated_licence("mine", None), moves.stated_licence("cc-by", "https://example.org/1"),
                 moves.stated_licence(None, None)):
        assert moves.character_record(rig, move)["classification"] == RESEARCH_ONLY
    clear_rig = {"license": {"name": "MIT"}, "classification": "commercial-clear"}
    assert moves.character_record(clear_rig, RESEARCH)["classification"] == RESEARCH_ONLY
    joined = moves.combined_licence([dict(CLEAR), dict(RESEARCH)])
    assert joined["classification"] == RESEARCH_ONLY and joined["use_limit"] == provenance.use_limit(RESEARCH_ONLY)


def test_sounds_join_by_the_same_rule():
    import sound_api
    joined = sound_api.combined_licence([{"license": dict(CLEAR)}, {"license": dict(RESEARCH)}])
    assert joined["classification"] == RESEARCH_ONLY and joined.get("verified") is not False
