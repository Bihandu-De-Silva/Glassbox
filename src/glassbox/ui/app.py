"""Start the pages with `streamlit run src/glassbox/ui/app.py`. Those of the staff are at /staff."""

import streamlit as st

from glassbox.ui.page import show_page
from glassbox.ui.staff import show_staff_page

# Applicants see no link to the staff pages. These are protected by the sign-in and not by that.
st.navigation(
    [
        st.Page(show_page, title="Glassbox", default=True),
        st.Page(show_staff_page, url_path="staff"),
    ],
    position="hidden",
).run()
