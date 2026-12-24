"""Phrases people use for categories, in Vietnamese and English, mapped to taxonomy categories.

A category matches a place when it appears anywhere in the place's taxonomy path, so `restaurant`
also covers `vietnamese_restaurant`.
"""

VI = {
    "quán cà phê|tiệm cà phê|cà phê|cafe|quán cafe|coffee|coffee shop|cafes|café": "coffee_shop cafe",
    "trà sữa|quán trà sữa|bubble tea|milk tea|boba": "bubble_tea_shop",
    "nhà hàng|quán ăn|restaurant|places to eat|chỗ ăn|ăn uống|food": "restaurant casual_eatery",
    "nhà hàng chay|quán chay|đồ chay|cơm chay|vegetarian|vegan|vegetarian restaurant": "vegetarian_restaurant vegan_restaurant",
    "hải sản|nhà hàng hải sản|quán hải sản|seafood": "seafood_restaurant",
    "đồ nướng|quán nướng|bbq|barbecue": "barbecue_restaurant",
    "nhà hàng nhật|đồ nhật|japanese restaurant|japanese food": "japanese_restaurant sushi_restaurant ramen_restaurant",
    "nhà hàng hàn quốc|đồ hàn|korean food|korean restaurant": "korean_restaurant",
    "nhà hàng ý|italian food": "italian_restaurant pizza_restaurant",
    "đồ ăn nhanh|thức ăn nhanh|fast food": "fast_food_restaurant",
    "tiệm bánh|bánh ngọt|bakery": "bakery",
    "quán kem|kem|ice cream": "ice_cream_shop",
    "quán bar|bar|pub|quán nhậu|quán bia|beer": "bar pub beer_garden beer_bar",
    "karaoke|quán karaoke": "karaoke_venue",
    "vũ trường|club|nightclub|night club": "dance_club",
    "khách sạn|hotel": "hotel",
    "nhà nghỉ|motel": "motel lodging",
    "homestay|căn hộ dịch vụ|serviced apartment": "holiday_rental_home service_apartment bed_and_breakfast lodging",
    "hostel": "hostel",
    "khu nghỉ dưỡng|resort": "resort",
    "bệnh viện|hospital": "hospital",
    "phòng khám|clinic|bác sĩ|doctor": "doctors_office outpatient_care_facility health_care family_practice",
    "nha khoa|phòng khám nha khoa|nha sĩ|dentist|dental clinic|dental": "dental_clinic cosmetic_dentistry",
    "nhà thuốc|hiệu thuốc|tiệm thuốc|quầy thuốc|pharmacy|drugstore": "pharmacy",
    "thú y|bác sĩ thú y|vet|veterinary|phòng khám thú y": "veterinarian",
    "cửa hàng thú cưng|pet shop": "pet_store",
    "spa|massage|mát xa": "spa health_spa massage_therapy",
    "tiệm tóc|cắt tóc|salon tóc|làm tóc|hair salon|hairdresser": "hair_salon barber",
    "tiệm cắt tóc nam|barber|barbershop|barber shop": "barber",
    "làm móng|tiệm nail|nail|nails|nail salon": "nail_salon",
    "thẩm mỹ viện|beauty salon": "beauty_salon",
    "phòng gym|phòng tập|gym|fitness": "gym",
    "yoga|phòng yoga": "yoga_studio",
    "hồ bơi|bể bơi|swimming pool": "swimming_pool",
    "sân bóng|sân bóng đá|football field": "soccer_field",
    "sân cầu lông|badminton": "badminton_court",
    "siêu thị|supermarket|tạp hóa|grocery|grocery store": "grocery_store warehouse_club_store superstore",
    "cửa hàng tiện lợi|convenience store|minimart": "convenience_store",
    "trung tâm thương mại|tttm|shopping mall|mall": "shopping_mall",
    "chợ|market": "farmers_market flea_market night_market",
    "chợ đêm|night market": "night_market",
    "cửa hàng điện thoại|phone shop|phone store": "mobile_phone_store",
    "cửa hàng điện máy|điện máy|electronics": "electronics_store appliance_store",
    "cửa hàng quần áo|shop quần áo|thời trang|clothing|clothes shop": "clothing_store fashion_and_apparel_store",
    "tiệm vàng|jewelry": "jewelry_store",
    "nhà sách|hiệu sách|bookshop|bookstore": "bookstore",
    "tiệm hoa|shop hoa|hoa tươi|florist|flower shop": "flowers_and_gifts_store",
    "vật liệu xây dựng|building materials": "building_supply_store",
    "nội thất|cửa hàng nội thất|furniture": "furniture_store",
    "ngân hàng|bank": "bank_or_credit_union bank",
    "atm|cây atm|máy atm": "atm",
    "bưu điện|post office": "post_office",
    "cây xăng|trạm xăng|xăng dầu|gas station|petrol station": "gas_station",
    "sửa xe|tiệm sửa xe|sửa xe máy|motorbike repair": "motorcycle_repair automotive_repair",
    "gara ô tô|gara|garage|sửa ô tô|sửa xe ô tô|car repair": "automotive_repair",
    "rửa xe|rửa xe ô tô|rửa xe máy|car wash": "car_wash auto_detailing",
    "bãi đỗ xe|bãi giữ xe|parking": "parking",
    "thuê xe máy|motorbike rental": "motorcycle_rental_service",
    "thuê xe|car rental": "car_rental_service",
    "trường học|school": "school elementary_school middle_school high_school",
    "trường mầm non|mầm non|mẫu giáo|nhà trẻ|kindergarten|preschool": "preschool day_care_preschool",
    "trường tiểu học|tiểu học|primary school": "elementary_school",
    "trường cấp 3|trường thpt|thpt|high school": "high_school",
    "trường đại học|đại học|university": "college_university",
    "trung tâm tiếng anh|trung tâm ngoại ngữ|english center|language school": "language_school",
    "chùa|pagoda|buddhist temple": "buddhist_place_of_worship",
    "nhà thờ|church": "christian_place_of_worship",
    "công viên|park": "park",
    "bảo tàng|museum": "museum",
    "rạp chiếu phim|rạp phim|cinema|movie theater": "movie_theater",
    "bãi biển|beach": "beach",
    "địa điểm du lịch|di tích|tourist attraction|attractions|sights": "historic_site monument museum",
    "sân bay|airport": "airport",
    "ga tàu|nhà ga|train station": "train_station",
    "bến xe|bus station": "bus_station",
    "công an|đồn công an|police|police station": "police_station",
    "ủy ban|ủy ban nhân dân|ubnd|government office": "government_office town_hall",
    "đại sứ quán|lãnh sự quán|embassy|consulate": "embassy",
    "bất động sản|môi giới nhà đất|real estate": "real_estate_service real_estate_agent",
    "công ty luật|luật sư|văn phòng luật|lawyer|law firm": "attorney_or_law_firm legal_service",
    "kế toán|accountant|accounting": "accountant",
    "công ty du lịch|travel agency": "travel_service tour_operator travel_company",
    "tiệm giặt|giặt ủi|giặt là|laundry|laundromat": "laundromat dry_cleaning",
    "tiệm in|in ấn|printing|print shop": "printing_service",
    "cửa hàng tiện nghi|cửa hàng|shop|store": "shopping",
}

# Dishes stay as words to find in names, but only among food places.
DISHES = ("phở|bún chả|bún bò huế|bún bò|bún đậu|bún|bánh mì|bánh xèo|bánh cuốn|cơm tấm|hủ tiếu|mì quảng|cao lầu|"
          "lẩu|gỏi cuốn|chả cá|bò kho|bún riêu|bún mắm|gà rán|pizza|sushi|burger|cháo|xôi|chè|ốc|nem nướng").split("|")

NEAR = "gần|cạnh|kế bên|xung quanh|quanh|near|nearby|close to|around|next to|by".split("|")
IN = "ở tại|ở|tại|trong|khu vực|in|at|within".split("|")
NEAR_ME = "gần đây|gần tôi|quanh đây|near me|nearby|around me|around here".split("|")

# Qualifiers the data cannot answer. They are dropped and reported back, never silently honoured.
UNSUPPORTED = ("ngon|rẻ|giá rẻ|yên tĩnh|đẹp|tốt nhất|tốt|nổi tiếng|sang trọng|uy tín|chất lượng|view đẹp|"
               "đang mở cửa|mở cửa|mở cửa 24h|24h|24/7|cheap|best|good|nice|quiet|cozy|popular|famous|top|luxury|"
               "affordable|open now|open|top rated|with wifi|có wifi|wifi|pet friendly|kid friendly|family friendly").split("|")
FILLER = "tìm|tìm kiếm|cho tôi|các|những|find|me|show|the|a|an|some|places|place|địa điểm|please|for|of|quán|tiệm".split("|")

# Provinces merged away in 2025 -> former capital, still the way most people describe the area.
OLD_PROVINCES = {
    "Bình Dương": "Thủ Dầu Một", "Bà Rịa - Vũng Tàu": "Vũng Tàu", "Bình Phước": "Đồng Xoài", "Long An": "Tân An",
    "Tiền Giang": "Mỹ Tho", "Bến Tre": "Bến Tre", "Trà Vinh": "Trà Vinh", "Sóc Trăng": "Sóc Trăng",
    "Hậu Giang": "Vị Thanh", "Bạc Liêu": "Bạc Liêu", "Kiên Giang": "Rạch Giá", "Ninh Thuận": "Phan Rang-Tháp Chàm",
    "Bình Thuận": "Phan Thiết", "Đắk Nông": "Gia Nghĩa", "Kon Tum": "Kon Tum", "Bình Định": "Quy Nhơn",
    "Phú Yên": "Tuy Hòa", "Quảng Nam": "Tam Kỳ", "Quảng Bình": "Đồng Hới", "Hải Dương": "Hải Dương",
    "Thái Bình": "Thái Bình", "Hà Nam": "Phủ Lý", "Nam Định": "Nam Định", "Bắc Giang": "Bắc Giang",
    "Vĩnh Phúc": "Vĩnh Yên", "Hòa Bình": "Hòa Bình", "Yên Bái": "Yên Bái", "Hà Giang": "Hà Giang", "Bắc Kạn": "Bắc Kạn",
}

# Districts merged into Thủ Đức in 2021. The data files them under Thủ Đức, so they need a centre and radius (approximate).
OLD_DISTRICTS = {"Quận 2": (10.7873, 106.7498, 5000), "Quận 9": (10.8428, 106.8287, 7500)}

# Phrases that contain a dish word but are not food.
NOT_DISH = "địa ốc|cao ốc|ốc vít".split("|")

# Landmarks whose English name is not a translation of the Vietnamese one.
LANDMARK_ALIASES = {
    "notre dame": "nha tho duc ba", "independence palace": "dinh doc lap", "reunification palace": "dinh doc lap",
    "hoan kiem lake": "ho hoan kiem", "sword lake": "ho hoan kiem", "west lake": "ho tay", "temple of literature": "van mieu quoc tu giam",
    "marble mountains": "ngu hanh son", "dragon bridge": "cau rong", "war remnants": "bao tang chung tich chien tranh",
    "bach dang wharf": "ben bach dang", "one pillar pagoda": "chua mot cot", "long bien bridge": "cau long bien",
    "walking street": "pho di bo", "japanese bridge": "chua cau", "japanese covered bridge": "chua cau",
}
