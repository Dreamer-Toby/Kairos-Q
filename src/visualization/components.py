from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import streamlit as st


@dataclass(frozen=True)
class PageContext:
    title: str
    subtitle: str = ""


def render_page_header(title: str, subtitle: str = "") -> None:
    st.title(title)
    if subtitle:
        st.caption(subtitle)


def date_range_inputs(prefix: str, *, start: date, end: date) -> tuple[date, date]:
    cols = st.columns(2)
    return (
        cols[0].date_input("开始日期", value=start, key=f"{prefix}_start"),
        cols[1].date_input("结束日期", value=end, key=f"{prefix}_end"),
    )


def show_key_values(payload: dict[str, Any]) -> None:
    for key, value in payload.items():
        st.write({str(key): value})
