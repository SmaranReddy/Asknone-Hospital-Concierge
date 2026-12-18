"""Test-only fix for a Streamlit 1.50 AppTest bug (the running app is not affected).

AppTest's ButtonGroup assumes a list value, but st.segmented_control / st.pills in single-select mode keep a
single value. AppTest then iterates the string ("English" -> "E", "n", ...) and every re-run fails with
'ValueError: content: "E" is not in list'. Wrap a scalar value in a list before computing the indices.
Remove this module when the pinned Streamlit version fixes AppTest.
"""
from streamlit.testing.v1 import element_tree as _et


def _indices(self):
    value = self.value
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        value = [value]
    return [self.options.index(self.format_func(v)) for v in value]


_et.ButtonGroup.indices = property(_indices)
