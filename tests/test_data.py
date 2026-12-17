from bugpilot_core.contracts import FieldInfo, FormInfo
from bugpilot_core.data import generate
from hypothesis import given
from hypothesis import strategies as st


@given(st.integers(min_value=0, max_value=100000))
def test_datasets_are_reproducible_and_have_constraint_provenance(seed):
    form = FormInfo(
        index=0,
        submit_label="Go",
        text="",
        fields=[FieldInfo(index=0, label="Secret", kind="password", required=True, min_length=8)],
    )
    data = generate([form], seed)
    assert data == generate([form], seed)
    assert len(data[0].values["0"]) >= 8
    negative = next(d for d in data if "-short_" in d.id)
    assert len(negative.values["0"]) == 7
    assert negative.expected == "reject"
    assert "minlength=8" in negative.source
    shortest_valid = next(d for d in data if "-min_valid_" in d.id)
    assert len(shortest_valid.values["0"]) == 8
    assert shortest_valid.expected == "accept"
