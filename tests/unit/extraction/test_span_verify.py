from app.extraction import UNVERIFIED_CAP, FieldOut, verify_field
from app.extraction.span import find_page, norm

PAGES = ["COMMERCIAL INVOICE\nQuantity: 5000\nUQC: PCS", "Item 2\nDescription: Men's  T-shirts"]


def test_norm_collapses_whitespace_and_case():
    assert norm("  Quantity:\n  5000 ") == "quantity: 5000"


def test_verified_field_keeps_confidence_and_page():
    f = verify_field(FieldOut(value="5000", snippet="Quantity: 5000", confidence=0.9), PAGES)
    assert f.verified_in_source and f.confidence == 0.9 and f.page == 1 and f.source == "pdf_text"
    assert f.snippet == "Quantity: 5000" and f.value == "5000"


def test_snippet_found_on_second_page_and_whitespace_tolerant():
    f = verify_field(FieldOut(value="Men's T-shirts", snippet="Description: Men's T-shirts"), PAGES)
    assert f.verified_in_source and f.page == 2


def test_missing_snippet_is_capped_and_unverified():
    f = verify_field(FieldOut(value="5000", snippet=None, confidence=0.99), PAGES)
    assert not f.verified_in_source and f.confidence <= UNVERIFIED_CAP


def test_snippet_not_in_text_is_capped_and_unverified():
    f = verify_field(FieldOut(value="6000", snippet="Quantity: 6000", confidence=0.95), PAGES)
    assert not f.verified_in_source and f.confidence <= UNVERIFIED_CAP and f.page is None


def test_value_not_inside_snippet_is_unverified():
    f = verify_field(FieldOut(value="9999", snippet="Quantity: 5000", confidence=0.95), PAGES)
    assert not f.verified_in_source and f.confidence <= UNVERIFIED_CAP


def test_null_value_has_zero_confidence():
    f = verify_field(FieldOut(value=None, snippet=None, confidence=0.9), PAGES)
    assert f.value is None and f.confidence == 0.0 and not f.verified_in_source


def test_blank_value_counts_as_missing():
    assert verify_field(FieldOut(value="  "), PAGES).value is None


def test_find_page_empty_snippet():
    assert find_page("", PAGES) is None
