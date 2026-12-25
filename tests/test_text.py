import pytest

from app import text as T


@pytest.mark.parametrize("raw,want", [
    ("25 Đường Nguyễn Huệ, Q.1, TP.HCM", "25 nguyen hue quan 1 ho chi minh"),
    ("25 duong Nguyen Hue, quan 1, tphcm", "25 nguyen hue quan 1 ho chi minh"),
    ("Tỉnh Bình Dương", "tinh binh duong"), ("Binh Duong", "binh duong"), ("Huyện Đơn Dương", "huyen don duong"), ("Hải Dương", "hai duong"),
    ("Thành phố Đà Nẵng", "thanh pho da nang"), ("106/5 phố Lê Thị Hồng Gấm", "106x5 le thi hong gam"),
    ("P7 Q3", "phuong 7 quan 3"), ("82 Đ. Phạm Thế Hiển", "82 pham the hien"), ("12 Đ Lê Lợi", "12 le loi"), ("Đường Dương Quảng Hàm", "duong quang ham"), ("", ""),
])
def test_fold_address(raw, want):
    assert T.fold_address(raw) == want


def test_house_number():
    assert T.house_number(T.fold_address("Số 106/5A Lê Lợi")) == "106x5a"
    assert T.house_number("le loi") is None


@pytest.mark.parametrize("v", ["+84 94 709 4742", "0947094742", "84947094742", "0947.094.742"])
def test_phone_key(v):
    assert T.phone_key(v) == "947094742"


def test_decomposed_unicode_folds_the_same():
    import unicodedata
    s = "Phở Đặng Tất"
    assert T.fold(unicodedata.normalize("NFD", s)) == T.fold(s) == "pho dang tat"


def test_cells_cover_the_box():
    cells = T.cells_for_box(10.77, 106.69, 10.79, 106.71)
    level = int(cells[0][1])
    for la, lo in ((10.77, 106.69), (10.79, 106.71), (10.78, 106.70)):
        assert T.cell(level, la, lo) in cells
    assert T.cells_for_box(8, 102, 23, 110) is None


def test_cells_outside_the_indexed_area():
    assert T.cells_for_box(40.6, -74.1, 40.8, -73.9) == []
    assert all("-" not in c for c in T.cells_for_box(-0.01, 106, 0.01, 106.01))
    assert T.cells_for_box(11.5, 107, 13.5, 109) is None and len(T.cells_for_box(11.5, 107, 13.5, 109, coarse=True)) == 9
