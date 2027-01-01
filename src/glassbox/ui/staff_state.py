"""What the staff pages remember between two actions."""

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx2
import streamlit as st

from glassbox.ui import client
from glassbox.ui.staff_client import Failed, Session
from glassbox.ui.text import format_date

# Everything that belongs to one person starts with these letters, so that signing out forgets it.
OWN = "staff"


@dataclass(frozen=True)
class Desk:
    """What every staff page needs: the language, the texts and who is signed in."""

    language: str
    text: Mapping[str, str]
    api_url: str

    @property
    def session(self) -> Session | None:
        session: Session | None = st.session_state.get("staff")
        return session

    def ask[T](self, call: Callable[[httpx2.Client, Session], T | Failed]) -> T | Failed:
        """Call the service. Whoever is not signed in any more comes back to the sign-in."""
        if self.session is None:
            return Failed("not_signed_in")
        with self._connect() as http:
            answer = call(http, self.session)
        if isinstance(answer, Failed) and answer.code == "not_signed_in":
            self.sign_out()
            st.session_state.sign_in_problem = "not_signed_in"
        return answer

    def explain(self, failed: Failed) -> str:
        unavailable = self.text["staff.problems.unavailable"]
        return self.text.get(f"staff.problems.{failed.code}", unavailable)

    def sign_out(self) -> None:
        for name in [name for name in st.session_state if str(name).startswith(OWN)]:
            del st.session_state[name]

    def write_time(self, moment: datetime) -> str:
        """Write a time as on the clock of the reader, or in UTC and saying so."""
        zone = st.context.timezone
        local = moment.astimezone(ZoneInfo(zone) if zone else ZoneInfo("UTC"))
        written = f"{format_date(local, self.language)}, {local:%H:%M}"
        return written if zone else f"{written} UTC"

    def _connect(self) -> AbstractContextManager[httpx2.Client]:
        return client.connect(self.api_url)
