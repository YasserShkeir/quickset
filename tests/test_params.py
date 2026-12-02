"""Which request parameters quickset accepts, read from a function signature."""

from __future__ import annotations

from typing import Annotated

import pytest

from quickset.errors import NotEligible
from quickset.params import ParamKind, ParamSource, ParamSpec, read_params


def test_path_and_query_parameters_are_told_apart() -> None:
    def handler(article_id: int, q: str, page: int = 2, draft: bool = False): ...

    assert read_params(handler, "/articles/{article_id}") == (
        ParamSpec("article_id", ParamKind.INT, ParamSource.PATH, required=True),
        ParamSpec("q", ParamKind.STR, ParamSource.QUERY, required=True),
        ParamSpec("page", ParamKind.INT, ParamSource.QUERY, required=False, default=2),
        ParamSpec("draft", ParamKind.BOOL, ParamSource.QUERY, required=False, default=False),
    )


def test_string_annotations_are_resolved() -> None:
    def handler(page: "int" = 1): ...  # noqa: UP037

    assert read_params(handler, "/x")[0].kind is ParamKind.INT


def _optional(author: int | None = None): ...
def _annotated(page: Annotated[int, "limit"] = 1): ...
def _untyped(page=1): ...
def _float(ratio: float = 1.0): ...
def _request(request, page: int = 1): ...
def _var_keyword(**filters: int): ...
def _bool_default_for_int(page: int = True): ...
def _none_default(page: int = None): ...  # noqa: RUF013
def _path_default(article_id: int = 1): ...
def _plain(page: int = 1): ...


@pytest.mark.parametrize(
    ("handler", "path", "code"),
    [
        (_optional, "/x", "param-type"),
        (_annotated, "/x", "param-type"),
        (_untyped, "/x", "param-type"),
        (_float, "/x", "param-type"),
        (_request, "/x", "request-param"),
        (_var_keyword, "/x", "param-kind"),
        # True is an int in Python, and it is not a plain int default.
        (_bool_default_for_int, "/x", "param-default"),
        (_none_default, "/x", "param-default"),
        (_path_default, "/x/{article_id}", "path-param-default"),
        (_plain, "/x/{missing}", "path-param-unused"),
        (_plain, "/x/{page:path}", "path-converter"),
    ],
)
def test_unsupported_signatures_are_refused_with_a_reason(handler, path: str, code: str) -> None:
    with pytest.raises(NotEligible) as refused:
        read_params(handler, path)
    assert refused.value.reason.code == code
