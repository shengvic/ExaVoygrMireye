"""Hand-written queries with the reading a person would expect: (query, category or None, area/landmark or None, name words or None)."""
from app.text import fold

CASES = [
    ("cà phê gần chợ Bến Thành", "coffee_shop", "near:Bến Thành", None),
    ("ca phe gan cho ben thanh", "coffee_shop", "near:Bến Thành", None),
    ("hotels in Da Nang", "hotel", "Đà Nẵng", None),
    ("khách sạn ở Đà Lạt", "hotel", "Đà Lạt", None),
    ("nhà thuốc quận 3", "pharmacy", "Quận 3", None),
    ("nha thuoc quan 3", "pharmacy", "Quận 3", None),
    ("pharmacy in District 7", "pharmacy", "Quận 7", None),
    ("bệnh viện Hà Nội", "hospital", "Hà Nội", None),
    ("Highlands Coffee quận 1", None, "Quận 1", "highlands"),
    ("phở quận Hoàn Kiếm", None, "Quận Hoàn Kiếm", "pho"),
    ("bún bò huế ở Đà Nẵng", None, "Đà Nẵng", "bun bo hue"),
    ("bánh mì Hội An", None, "Hội An", "banh mi"),
    ("spa quận 2 yên tĩnh", "spa", "Quận 2", None),
    ("vegetarian restaurants in Hanoi", "vegetarian_restaurant", "Hà Nội", None),
    ("nhà hàng hải sản Vũng Tàu", "seafood_restaurant", "Vũng Tàu", None),
    ("ATM near Ben Thanh market", "atm", "near:Bến Thành", None),
    ("siêu thị Bình Dương", "grocery_store", "Bình Dương", None),
    ("trường mầm non Gò Vấp", "preschool", "Quận Gò Vấp", None),
    ("cây xăng Cần Thơ", "gas_station", "Cần Thơ", None),
    ("khách sạn Rex", "hotel", None, "rex"),
    ("Vincom Đồng Khởi", None, None, "vincom dong khoi"),
    ("gym near Landmark 81", "gym", "near:Landmark 81", None),
    ("chùa ở Huế", "buddhist_place_of_worship", "Huế", None),
    ("coffee shop near Hoan Kiem Lake", "coffee_shop", "near:Hoàn Kiếm", None),
    ("nha khoa Bình Thạnh", "dental_clinic", "Quận Bình Thạnh", None),
    ("sửa xe máy quận Tân Bình", "motorcycle_repair", "Quận Tân Bình", None),
    ("homestay Sa Pa", "holiday_rental_home", "Sa Pa", None),
    ("resorts in Phu Quoc", "resort", "Phú Quốc", None),
    ("best pizza in Ho Chi Minh City", None, "Hồ Chí Minh", "pizza"),
    ("karaoke Nha Trang", "karaoke_venue", "Nha Trang", None),
    ("bảo tàng TP.HCM", "museum", "Hồ Chí Minh", None),
    ("quán ăn gần Đại học Bách khoa Hà Nội", "restaurant", "near:Bách", None),
    ("trà sữa Phúc Long", "bubble_tea_shop", None, "phuc long"),
    ("ngân hàng Vietcombank Hải Phòng", "bank_or_credit_union", "Hải Phòng", "vietcombank"),
    ("đại sứ quán ở Hà Nội", "embassy", "Hà Nội", None),
    ("lẩu dê quận 5", None, "Quận 5", "lau de"),
    ("english center in Da Nang", "language_school", "Đà Nẵng", None),
    ("rạp chiếu phim Thủ Đức", "movie_theater", "Thủ Đức", None),
    ("khách sạn gần sân bay Tân Sơn Nhất", "hotel", "near:Tân Sơn Nhất", None),
    ("cửa hàng tiện lợi phường Bến Thành", "convenience_store", "Phường Bến Thành", None),
]

# Written after the engine was finished and never used to tune it.
HOLDOUT = [
    ("tiệm bánh ở Quy Nhơn", "bakery", "Quy Nhơn", None), ("quan nhau quan go vap", "bar", "Quận Gò Vấp", None),
    ("Circle K near Turtle Lake", None, "near:Hồ Con Rùa", "circle k"), ("museums in Hue", "museum", "Huế", None),
    ("hiệu sách gần hồ Hoàn Kiếm", "bookstore", "near:Hoàn Kiếm", None), ("cơm tấm quận Phú Nhuận", None, "Quận Phú Nhuận", "com tam"),
    ("Pizza 4P's Đà Nẵng", None, "Đà Nẵng", "pizza"), ("bến xe Miền Đông", "bus_station", None, "mien dong"),
    ("khách sạn Hạ Long có wifi", "hotel", "Hạ Long", None), ("dentist in Nha Trang", "dental_clinic", "Nha Trang", None),
    ("giặt ủi Thủ Đức", "laundromat", "Thủ Đức", None), ("post office in Can Tho", "post_office", "Cần Thơ", None),
    ("nhà thờ ở Nam Định", "christian_place_of_worship", "Nam Định", None), ("bún chả quận Ba Đình", None, "Quận Ba Đình", "bun cha"),
    ("yoga studios in Tay Ho", "yoga_studio", "Tây Hồ", None), ("trường đại học ở Thái Nguyên", "college_university", "Thái Nguyên", None),
    ("sân bay Cam Ranh", "airport", "Cam Ranh", None), ("thú y quận 7", "veterinarian", "Quận 7", None),
    ("cho dem Phu Quoc", "night_market", "Phú Quốc", None), ("luật sư Hải Dương", "attorney_or_law_firm", "Hải Dương", None),
    ("Thế Giới Di Động Buôn Ma Thuột", None, "Buôn Ma Thuột", "the gioi di dong"), ("bakery near Opera House Hanoi", "bakery", "near:Opera", None),
    ("cửa hàng nội thất Bắc Ninh", "furniture_store", "Bắc Ninh", None), ("rửa xe ô tô quận Hà Đông", "car_wash", "Quận Hà Đông", None),
    ("beaches in Da Nang", "beach", "Đà Nẵng", None),
]


def check(engine, case):
    q, cat, where, words = case
    r = engine.search(q, limit=5)
    i = r["interpreted"]
    bad = []
    if cat and cat not in i["categories"]:
        bad.append(f"category={i['categories']}")
    if not cat and i["categories"] and not words:
        bad.append(f"category={i['categories']}")
    if where and where.startswith("near:"):
        if not i["near"] or fold(where[5:]) not in fold(i["near"]["name"]):
            bad.append(f"near={i['near']}")
    elif where:
        if not i["area"] or where.lower() not in i["area"]["name"].lower():
            bad.append(f"area={i['area']}")
    elif i["area"]:
        bad.append(f"unexpected area={i['area']}")
    if words and (i["text"] or "") != words and words not in (i["text"] or ""):
        bad.append(f"text={i['text']}")
    if not words and i["text"]:
        bad.append(f"text={i['text']}")
    if not r["results"]:
        bad.append("no results")
    return bad, r


if __name__ == "__main__":
    import sys
    from app.engine import Engine
    e = Engine(sys.argv[1] if len(sys.argv) > 1 else "data/places.db")
    for label, cases in (("tuned", CASES), ("holdout", HOLDOUT)):
        ok = 0
        for c in cases:
            bad, r = check(e, c)
            ok += not bad
            print("ok  " if not bad else "FAIL", c[0], "→", r["results"][0]["name"] if r["results"] else "-", bad or "")
        print(f"{label}: {ok}/{len(cases)} = {ok/len(cases):.1%}")
