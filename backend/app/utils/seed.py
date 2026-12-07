"""Idempotent database seed script for initial roles, users, catalog, and checkout config."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import (
    Address,
    Category,
    CommissionRule,
    Coupon,
    DeliveryPartner,
    Inventory,
    Product,
    ProductImage,
    ProductVariant,
    Role,
    Seller,
    SellerStaff,
    ShippingMethod,
    Store,
    User,
)
from app.services.rbac_service import ensure_user_role, seed_rbac
from app.utils.security import hash_password


def seed_database(db: Session) -> dict[str, int]:
    """Populate initial roles, users, categories, products, shipping methods, and coupons."""
    counts = {
        "roles": 0,
        "users": 0,
        "categories": 0,
        "products": 0,
        "shipping_methods": 0,
        "coupons": 0,
    }

    # 1. RBAC Roles & Permissions
    role_map = seed_rbac(db)
    counts["roles"] = len(role_map)

    # 2. Sample Marketplace Accounts across all 7 roles
    demo_users = [
        {
            "email": "superadmin@novamart.com",
            "full_name": "NovaMart Super Admin",
            "phone": "+1-555-0101",
            "password": "SuperAdmin@12345",
            "role": "super_admin",
            "is_verified": True,
        },
        {
            "email": "admin@novamart.com",
            "full_name": "NovaMart Admin",
            "phone": "+1-555-0100",
            "password": "Admin@12345",
            "role": "admin",
            "is_verified": True,
        },
        {
            "email": "customer@novamart.com",
            "full_name": "Alex Morgan",
            "phone": "+1-555-0142",
            "password": "Customer@12345",
            "role": "customer",
            "is_verified": True,
        },
        {
            "email": "seller@novamart.com",
            "full_name": "Elena Vance",
            "phone": "+1-555-0210",
            "password": "Seller@12345",
            "role": "seller",
            "is_verified": True,
        },
        {
            "email": "seller2@novamart.com",
            "full_name": "Marcus Chen",
            "phone": "+1-555-0220",
            "password": "Seller@12345",
            "role": "seller",
            "is_verified": True,
        },
        {
            "email": "staff@novamart.com",
            "full_name": "Priya Patel",
            "phone": "+1-555-0230",
            "password": "Staff@12345",
            "role": "seller_staff",
            "is_verified": True,
        },
        {
            "email": "delivery@novamart.com",
            "full_name": "Carlos Rivera",
            "phone": "+1-555-0310",
            "password": "Delivery@12345",
            "role": "delivery_staff",
            "is_verified": True,
        },
        {
            "email": "support@novamart.com",
            "full_name": "Hannah Kim",
            "phone": "+1-555-0410",
            "password": "Support@12345",
            "role": "support_agent",
            "is_verified": True,
        },
    ]
    user_by_email: dict[str, User] = {}
    for udata in demo_users:
        user = db.scalar(select(User).where(User.email == udata["email"]))
        if not user:
            user = User(
                role_id=role_map[udata["role"]].id,
                full_name=udata["full_name"],
                email=udata["email"],
                phone=udata["phone"],
                password_hash=hash_password(udata["password"]),
                is_active=True,
                is_verified=udata["is_verified"],
            )
            db.add(user)
            db.flush()
            counts["users"] += 1

            if udata["role"] in {"customer", "buyer"}:
                db.add(
                    Address(
                        user_id=user.id,
                        label="Home",
                        full_name=user.full_name,
                        phone=udata["phone"],
                        address_line1="742 Evergreen Terrace",
                        city="Austin",
                        state="TX",
                        postal_code="78701",
                        country="United States",
                        is_default=True,
                    )
                )
        ensure_user_role(db, user.id, user.role_id)
        if udata["role"] == "customer":
            ensure_user_role(db, user.id, role_map["buyer"].id)
        user_by_email[udata["email"]] = user

    # 2b. Seed Approved Sellers, Stores, Seller Staff, Delivery Partner & Global Commission Rule
    seller1 = db.scalar(select(Seller).where(Seller.user_id == user_by_email["seller@novamart.com"].id))
    if not seller1:
        seller1 = Seller(
            user_id=user_by_email["seller@novamart.com"].id,
            business_name="NovaMart Official Retail LLC",
            legal_name="NovaMart Official Retail LLC",
            business_type="company",
            tax_id="US-94-1002341",
            business_email="seller@novamart.com",
            business_phone="+1-555-0210",
            business_address="500 Market Street, Suite 400",
            city="Austin",
            country="United States",
            status="approved",
            verified_at=datetime.now(timezone.utc),
            verified_by=user_by_email["admin@novamart.com"].id,
            delivery_mode_preference="hybrid",
        )
        db.add(seller1)
        db.flush()

    store1 = db.scalar(select(Store).where(Store.seller_id == seller1.id))
    if not store1:
        store1 = Store(
            seller_id=seller1.id,
            name="NovaMart Official",
            slug="novamart-official",
            description="Curated electronics, apparel, and home essentials fulfilled by NovaMart Express.",
            contact_email="seller@novamart.com",
            contact_phone="+1-555-0210",
            pickup_address="500 Market Street, Suite 400",
            pickup_city="Austin",
            pickup_postal_code="78701",
            pickup_country="United States",
            supports_platform_delivery=True,
            supports_seller_delivery=True,
            is_active=True,
            rating_avg=Decimal("4.85"),
        )
        db.add(store1)
        db.flush()

    seller2 = db.scalar(select(Seller).where(Seller.user_id == user_by_email["seller2@novamart.com"].id))
    if not seller2:
        seller2 = Seller(
            user_id=user_by_email["seller2@novamart.com"].id,
            business_name="Apex Urban Goods Inc.",
            legal_name="Apex Urban Goods Inc.",
            business_type="company",
            tax_id="US-88-5519023",
            business_email="seller2@novamart.com",
            business_phone="+1-555-0220",
            business_address="1200 Congress Ave, Floor 3",
            city="Austin",
            country="United States",
            status="approved",
            verified_at=datetime.now(timezone.utc),
            verified_by=user_by_email["admin@novamart.com"].id,
            delivery_mode_preference="hybrid",
        )
        db.add(seller2)
        db.flush()

    store2 = db.scalar(select(Store).where(Store.seller_id == seller2.id))
    if not store2:
        store2 = Store(
            seller_id=seller2.id,
            name="Apex Urban Goods",
            slug="apex-urban-goods",
            description="Independent lifestyle, fitness, skincare, and travel gear boutique.",
            contact_email="seller2@novamart.com",
            contact_phone="+1-555-0220",
            pickup_address="1200 Congress Ave, Floor 3",
            pickup_city="Austin",
            pickup_postal_code="78701",
            pickup_country="United States",
            supports_platform_delivery=True,
            supports_seller_delivery=True,
            is_active=True,
            rating_avg=Decimal("4.78"),
        )
        db.add(store2)
        db.flush()

    staff_link = db.scalar(
        select(SellerStaff).where(
            SellerStaff.seller_id == seller1.id,
            SellerStaff.user_id == user_by_email["staff@novamart.com"].id,
        )
    )
    if not staff_link:
        db.add(
            SellerStaff(
                seller_id=seller1.id,
                user_id=user_by_email["staff@novamart.com"].id,
                staff_role="manager",
                is_active=True,
            )
        )

    if not db.scalar(select(DeliveryPartner).where(DeliveryPartner.code == "NM-EXP")):
        db.add(
            DeliveryPartner(
                name="NovaMart Express Logistics",
                code="NM-EXP",
                contact_name="Dispatch Center",
                contact_phone="+1-555-0300",
                contact_email="dispatch@novamart.com",
                is_active=True,
            )
        )

    if not db.scalar(select(CommissionRule).where(CommissionRule.scope == "global", CommissionRule.is_active.is_(True))):
        db.add(
            CommissionRule(
                name="Standard Marketplace Commission",
                scope="global",
                rate_percent=Decimal("10.00"),
                is_active=True,
            )
        )
    db.flush()

    # 3. Initial 6 Categories + Subcategories
    categories_spec = [
        {
            "name": "Electronics",
            "slug": "electronics",
            "description": "Smart gadgets, audio gear, wearables, and everyday tech essentials.",
            "image_url": "https://images.unsplash.com/photo-1498049794561-7780e7231661?auto=format&fit=crop&w=800&q=80",
            "sort_order": 1,
            "children": [
                ("Audio & Headphones", "audio-headphones", "Wireless headphones, earbuds, and portable speakers."),
                ("Smart Wearables", "smart-wearables", "Smartwatches and connected fitness trackers."),
            ],
        },
        {
            "name": "Fashion & Clothing",
            "slug": "fashion-clothing",
            "description": "Contemporary apparel crafted for comfort and modern everyday style.",
            "image_url": "https://images.unsplash.com/photo-1445205170230-053b83016050?auto=format&fit=crop&w=800&q=80",
            "sort_order": 2,
            "children": [
                ("Men's Apparel", "mens-apparel", "Jackets, shirts, and tailored everyday wear for men."),
                ("Women's Apparel", "womens-apparel", "Dresses, knitwear, and seasonal essentials for women."),
            ],
        },
        {
            "name": "Home & Kitchen",
            "slug": "home-kitchen",
            "description": "Functional cookware, coffee brewers, and minimalist home upgrades.",
            "image_url": "https://images.unsplash.com/photo-1556911220-bff31c812dba?auto=format&fit=crop&w=800&q=80",
            "sort_order": 3,
            "children": [
                ("Kitchen Appliances", "kitchen-appliances", "Espresso makers, blenders, and countertop tools."),
                ("Home Decor", "home-decor", "Lighting, ceramics, and cozy living room accents."),
            ],
        },
        {
            "name": "Beauty & Personal Care",
            "slug": "beauty-personal-care",
            "description": "Clean skincare, serums, and daily personal care essentials.",
            "image_url": "https://images.unsplash.com/photo-1596462502278-27bfdc403348?auto=format&fit=crop&w=800&q=80",
            "sort_order": 4,
            "children": [
                ("Skincare", "skincare", "Hydrating serums, cleansers, and daily SPF protection."),
                ("Grooming", "grooming", "Precision trimmers and self-care kits."),
            ],
        },
        {
            "name": "Sports & Fitness",
            "slug": "sports-fitness",
            "description": "Performance training gear, yoga mats, and recovery equipment.",
            "image_url": "https://images.unsplash.com/photo-1517836357463-d25dfeac3438?auto=format&fit=crop&w=800&q=80",
            "sort_order": 5,
            "children": [
                ("Gym Equipment", "gym-equipment", "Dumbbells, resistance bands, and home gym gear."),
                ("Activewear", "activewear", "Breathable training apparel and running accessories."),
            ],
        },
        {
            "name": "Bags & Accessories",
            "slug": "bags-accessories",
            "description": "Commuter backpacks, leather totes, and timeless accessories.",
            "image_url": "https://images.unsplash.com/photo-1553062407-98eeb64c6a62?auto=format&fit=crop&w=800&q=80",
            "sort_order": 6,
            "children": [
                ("Backpacks & Travel", "backpacks-travel", "Laptop backpacks, weekender bags, and organizers."),
                ("Watches & Eyewear", "watches-eyewear", "Minimalist watches and polarized sunglasses."),
            ],
        },
    ]

    cat_by_slug: dict[str, Category] = {}
    for cspec in categories_spec:
        parent = db.scalar(select(Category).where(Category.slug == cspec["slug"]))
        if not parent:
            parent = Category(
                name=cspec["name"],
                slug=cspec["slug"],
                description=cspec["description"],
                image_url=cspec["image_url"],
                sort_order=cspec["sort_order"],
                is_active=True,
            )
            db.add(parent)
            db.flush()
            counts["categories"] += 1
        cat_by_slug[parent.slug] = parent

        for idx, (child_name, child_slug, child_desc) in enumerate(cspec["children"], start=1):
            child = db.scalar(select(Category).where(Category.slug == child_slug))
            if not child:
                child = Category(
                    parent_id=parent.id,
                    name=child_name,
                    slug=child_slug,
                    description=child_desc,
                    is_active=True,
                    sort_order=idx,
                )
                db.add(child)
                db.flush()
                counts["categories"] += 1
            cat_by_slug[child.slug] = child

    # 4. Sample Products across all 6 categories
    products_spec = [
        {
            "category_slug": "audio-headphones",
            "name": "AeroSound Pro ANC Wireless Headphones",
            "slug": "aerosound-pro-anc-headphones",
            "sku": "EL-AUD-001",
            "brand": "AeroSound",
            "short_description": "Hybrid active noise cancellation with 45-hour battery life and spatial audio.",
            "description": "Engineered with 40mm custom acoustic drivers, hybrid ANC up to 42dB, multipoint Bluetooth 5.4, and plush memory-foam ear cushions for all-day listening.",
            "price": Decimal("249.99"),
            "discount_price": Decimal("199.99"),
            "is_featured": True,
            "is_trending": True,
            "is_best_seller": True,
            "rating_avg": Decimal("4.80"),
            "review_count": 42,
            "sales_count": 185,
            "images": [
                "https://images.unsplash.com/photo-1505740420928-5e560c06d30e?auto=format&fit=crop&w=900&q=80",
                "https://images.unsplash.com/photo-1583394838336-acd977736f90?auto=format&fit=crop&w=900&q=80",
            ],
            "variants": [
                {"sku": "EL-AUD-001-BLK", "size": "One Size", "color": "Matte Black", "color_hex": "#18181b", "qty": 30},
                {"sku": "EL-AUD-001-SLV", "size": "One Size", "color": "Silver", "color_hex": "#d4d4d8", "qty": 18},
            ],
        },
        {
            "category_slug": "smart-wearables",
            "name": "PulseFit Series 5 AMOLED Smartwatch",
            "slug": "pulsefit-series-5-smartwatch",
            "sku": "EL-WRB-002",
            "brand": "PulseFit",
            "short_description": "Always-on 1.43\" AMOLED display, dual-band GPS, and 10-day battery.",
            "description": "Track workouts, heart rate variability, sleep stages, and notifications in a sleek aerospace-aluminum case with 5ATM water resistance.",
            "price": Decimal("189.00"),
            "discount_price": Decimal("159.00"),
            "is_featured": True,
            "is_trending": True,
            "is_best_seller": False,
            "rating_avg": Decimal("4.65"),
            "review_count": 29,
            "sales_count": 112,
            "images": [
                "https://images.unsplash.com/photo-1523275335684-37898b6baf30?auto=format&fit=crop&w=900&q=80",
                "https://images.unsplash.com/photo-1579586337278-3befd40fd17a?auto=format&fit=crop&w=900&q=80",
            ],
            "variants": [
                {"sku": "EL-WRB-002-OBS", "size": "44mm", "color": "Obsidian", "color_hex": "#0f172a", "qty": 25},
                {"sku": "EL-WRB-002-SND", "size": "40mm", "color": "Sandstone", "color_hex": "#d6d3d1", "qty": 14},
            ],
        },
        {
            "category_slug": "mens-apparel",
            "name": "Nordic Merinos Crewneck Knit Sweater",
            "slug": "nordic-merino-crewneck-sweater",
            "sku": "FC-MEN-003",
            "brand": "Kestrel & Co.",
            "short_description": "100% extra-fine merino wool sweater with breathable all-season weight.",
            "description": "Tailored modern fit knit from sustainably sourced extra-fine merino wool. Naturally temperature-regulating and odor-resistant.",
            "price": Decimal("98.00"),
            "discount_price": Decimal("79.00"),
            "is_featured": True,
            "is_trending": False,
            "is_best_seller": True,
            "rating_avg": Decimal("4.75"),
            "review_count": 36,
            "sales_count": 140,
            "images": [
                "https://images.unsplash.com/photo-1576566588028-4147f3842f27?auto=format&fit=crop&w=900&q=80",
                "https://images.unsplash.com/photo-1620799140408-edc6dcb6d633?auto=format&fit=crop&w=900&q=80",
            ],
            "variants": [
                {"sku": "FC-MEN-003-M-NVY", "size": "M", "color": "Navy", "color_hex": "#1e3a8a", "qty": 22},
                {"sku": "FC-MEN-003-L-NVY", "size": "L", "color": "Navy", "color_hex": "#1e3a8a", "qty": 16},
                {"sku": "FC-MEN-003-M-OAT", "size": "M", "color": "Oatmeal", "color_hex": "#e7e5e4", "qty": 19},
            ],
        },
        {
            "category_slug": "womens-apparel",
            "name": "Linen Blend Relaxed Trench Coat",
            "slug": "linen-blend-relaxed-trench-coat",
            "sku": "FC-WMN-004",
            "brand": "Atelier Vela",
            "short_description": "Fluid draped silhouette with storm flap and detachable waist tie.",
            "description": "Crafted from a breathable European flax and organic cotton blend, ideal for transitional layering from office to weekend.",
            "price": Decimal("165.00"),
            "discount_price": None,
            "is_featured": False,
            "is_trending": True,
            "is_best_seller": False,
            "rating_avg": Decimal("4.70"),
            "review_count": 18,
            "sales_count": 64,
            "images": [
                "https://images.unsplash.com/photo-1591047139829-d91aecb6caea?auto=format&fit=crop&w=900&q=80",
                "https://images.unsplash.com/photo-1539533018447-63fcce2678e3?auto=format&fit=crop&w=900&q=80",
            ],
            "variants": [
                {"sku": "FC-WMN-004-S-KHK", "size": "S", "color": "Warm Khaki", "color_hex": "#c2b280", "qty": 12},
                {"sku": "FC-WMN-004-M-KHK", "size": "M", "color": "Warm Khaki", "color_hex": "#c2b280", "qty": 15},
            ],
        },
        {
            "category_slug": "kitchen-appliances",
            "name": "BaristaCraft Precision Pour-Over Kettle",
            "slug": "baristacraft-precision-kettle",
            "sku": "HK-KIT-005",
            "brand": "BaristaCraft",
            "short_description": "Variable temperature gooseneck electric kettle with PID hold control.",
            "description": "1200W quick-heat stainless steel kettle featuring degree-accurate temperature presets, built-in brew stopwatch, and balanced gooseneck spout.",
            "price": Decimal("119.00"),
            "discount_price": Decimal("94.99"),
            "is_featured": True,
            "is_trending": True,
            "is_best_seller": True,
            "rating_avg": Decimal("4.90"),
            "review_count": 58,
            "sales_count": 210,
            "images": [
                "https://images.unsplash.com/photo-1517668808822-9ebb02f2a0e6?auto=format&fit=crop&w=900&q=80",
                "https://images.unsplash.com/photo-1495474472287-4d71bcdd2085?auto=format&fit=crop&w=900&q=80",
            ],
            "variants": [
                {"sku": "HK-KIT-005-BLK", "size": "0.9L", "color": "Matte Black", "color_hex": "#18181b", "qty": 28},
                {"sku": "HK-KIT-005-WHT", "size": "0.9L", "color": "Ceramic White", "color_hex": "#f8fafc", "qty": 4},
            ],
        },
        {
            "category_slug": "home-decor",
            "name": "Solstice Architectural Table Lamp",
            "slug": "solstice-architectural-table-lamp",
            "sku": "HK-DEC-006",
            "brand": "Lumen Studio",
            "short_description": "Dimmable warm-glow LED lamp in spun anodized aluminum.",
            "description": "Minimalist cordless ambient lamp with 3-stage touch dimming and USB-C rechargeable battery lasting up to 36 hours.",
            "price": Decimal("74.00"),
            "discount_price": None,
            "is_featured": False,
            "is_trending": False,
            "is_best_seller": False,
            "rating_avg": Decimal("4.55"),
            "review_count": 14,
            "sales_count": 49,
            "images": [
                "https://images.unsplash.com/photo-1507473885765-e6ed057f782c?auto=format&fit=crop&w=900&q=80",
            ],
            "variants": [],
            "default_qty": 20,
        },
        {
            "category_slug": "skincare",
            "name": "Botanica Barrier Repair Hyaluronic Serum",
            "slug": "botanica-hyaluronic-serum",
            "sku": "BP-SKN-007",
            "brand": "Botanica Lab",
            "short_description": "Multi-molecular hyaluronic acid + niacinamide 5% hydrating complex.",
            "description": "Fragrance-free, dermatologist-tested serum that visibly plumps fine lines and strengthens the skin moisture barrier.",
            "price": Decimal("42.00"),
            "discount_price": Decimal("34.00"),
            "is_featured": True,
            "is_trending": True,
            "is_best_seller": True,
            "rating_avg": Decimal("4.85"),
            "review_count": 64,
            "sales_count": 275,
            "images": [
                "https://images.unsplash.com/photo-1620916566398-39f1143ab7be?auto=format&fit=crop&w=900&q=80",
                "https://images.unsplash.com/photo-1556228720-195a672e8a03?auto=format&fit=crop&w=900&q=80",
            ],
            "variants": [
                {"sku": "BP-SKN-007-30ML", "size": "30ml", "color": "Standard", "color_hex": "#e2e8f0", "qty": 45},
                {"sku": "BP-SKN-007-50ML", "size": "50ml", "color": "Value Size", "color_hex": "#cbd5e1", "price_adjustment": Decimal("14.00"), "qty": 20},
            ],
        },
        {
            "category_slug": "grooming",
            "name": "Precision Titanium Beard & Hair Trimmer",
            "slug": "precision-titanium-trimmer",
            "sku": "BP-GRM-008",
            "brand": "Verve Grooming",
            "short_description": "Waterproof cordless trimmer with 20 lock-in length settings.",
            "description": "Self-sharpening titanium-coated blades, quiet high-torque motor, and 90-minute quick-charge lithium battery.",
            "price": Decimal("68.00"),
            "discount_price": Decimal("54.00"),
            "is_featured": False,
            "is_trending": False,
            "is_best_seller": True,
            "rating_avg": Decimal("4.60"),
            "review_count": 21,
            "sales_count": 95,
            "images": [
                "https://images.unsplash.com/photo-1621607512214-68297480165e?auto=format&fit=crop&w=900&q=80",
            ],
            "variants": [],
            "default_qty": 24,
        },
        {
            "category_slug": "gym-equipment",
            "name": "ApexGrip Pro Non-Slip Yoga & Training Mat",
            "slug": "apexgrip-pro-yoga-mat",
            "sku": "SF-GYM-009",
            "brand": "ApexFit",
            "short_description": "6mm high-density eco natural rubber mat with laser alignment lines.",
            "description": "Superior wet-and-dry traction for yoga, HIIT, and mobility training. Includes carry strap.",
            "price": Decimal("64.00"),
            "discount_price": Decimal("49.00"),
            "is_featured": True,
            "is_trending": True,
            "is_best_seller": False,
            "rating_avg": Decimal("4.78"),
            "review_count": 33,
            "sales_count": 118,
            "images": [
                "https://images.unsplash.com/photo-1601925260368-ae2f83cf8b7f?auto=format&fit=crop&w=900&q=80",
            ],
            "variants": [
                {"sku": "SF-GYM-009-SAG", "size": "183x68cm", "color": "Sage Green", "color_hex": "#6b8e78", "qty": 26},
                {"sku": "SF-GYM-009-CHR", "size": "183x68cm", "color": "Charcoal", "color_hex": "#334155", "qty": 32},
            ],
        },
        {
            "category_slug": "activewear",
            "name": "StrideLite Seamless Running Jacket",
            "slug": "stridelite-running-jacket",
            "sku": "SF-ACT-010",
            "brand": "ApexFit",
            "short_description": "Wind-resistant ultralight packable shell with 360-degree reflectivity.",
            "description": "Laser-perforated back ventilation zones and DWR water-repellent finish built for year-round outdoor runs.",
            "price": Decimal("115.00"),
            "discount_price": None,
            "is_featured": False,
            "is_trending": True,
            "is_best_seller": False,
            "rating_avg": Decimal("4.50"),
            "review_count": 12,
            "sales_count": 41,
            "images": [
                "https://images.unsplash.com/photo-1556906781-9a412961c28c?auto=format&fit=crop&w=900&q=80",
            ],
            "variants": [
                {"sku": "SF-ACT-010-M-CBT", "size": "M", "color": "Cobalt", "color_hex": "#2563eb", "qty": 16},
                {"sku": "SF-ACT-010-L-CBT", "size": "L", "color": "Cobalt", "color_hex": "#2563eb", "qty": 11},
            ],
        },
        {
            "category_slug": "backpacks-travel",
            "name": "MetroPack 24L Weatherproof Commuter Backpack",
            "slug": "metropack-24l-commuter-backpack",
            "sku": "BA-TRV-011",
            "brand": "NomadGear",
            "short_description": "16\" padded laptop sleeve, luggage pass-through, and recycled ballistic nylon.",
            "description": "Designed for daily transit and weekend carry-on travel with YKK AquaGuard zippers, hidden passport pocket, and breathable back panel.",
            "price": Decimal("135.00"),
            "discount_price": Decimal("109.00"),
            "is_featured": True,
            "is_trending": True,
            "is_best_seller": True,
            "rating_avg": Decimal("4.88"),
            "review_count": 47,
            "sales_count": 168,
            "images": [
                "https://images.unsplash.com/photo-1553062407-98eeb64c6a62?auto=format&fit=crop&w=900&q=80",
                "https://images.unsplash.com/photo-1581605405669-fcdf81165afa?auto=format&fit=crop&w=900&q=80",
            ],
            "variants": [
                {"sku": "BA-TRV-011-BLK", "size": "24L", "color": "Jet Black", "color_hex": "#111827", "qty": 34},
                {"sku": "BA-TRV-011-OLV", "size": "24L", "color": "Olive", "color_hex": "#4d5d44", "qty": 3},
            ],
        },
        {
            "category_slug": "watches-eyewear",
            "name": "Solara Polarized Acetate Sunglasses",
            "slug": "solara-polarized-sunglasses",
            "sku": "BA-EYE-012",
            "brand": "Solara",
            "short_description": "Hand-finished Italian acetate frames with UV400 polarized lenses.",
            "description": "Lightweight tortoise frames fitted with scratch-resistant anti-reflective lenses and hard travel case.",
            "price": Decimal("88.00"),
            "discount_price": Decimal("69.00"),
            "is_featured": False,
            "is_trending": False,
            "is_best_seller": True,
            "rating_avg": Decimal("4.72"),
            "review_count": 25,
            "sales_count": 88,
            "images": [
                "https://images.unsplash.com/photo-1511499767150-a48a237f0083?auto=format&fit=crop&w=900&q=80",
            ],
            "variants": [
                {"sku": "BA-EYE-012-TRT", "size": "Standard", "color": "Tortoise", "color_hex": "#78350f", "qty": 22},
                {"sku": "BA-EYE-012-BLK", "size": "Standard", "color": "Gloss Black", "color_hex": "#09090b", "qty": 19},
            ],
        },
    ]

    for idx_prod, pspec in enumerate(products_spec):
        assigned_seller = seller1 if idx_prod < 6 else seller2
        assigned_store = store1 if idx_prod < 6 else store2
        product = db.scalar(select(Product).where(Product.slug == pspec["slug"]))
        if product:
            if product.seller_id is None:
                product.seller_id = assigned_seller.id
                product.store_id = assigned_store.id
                product.approval_status = "approved"
            continue

        category = cat_by_slug[pspec["category_slug"]]
        product = Product(
            category_id=category.id,
            seller_id=assigned_seller.id,
            store_id=assigned_store.id,
            approval_status="approved",
            approved_by=user_by_email["admin@novamart.com"].id,
            approved_at=datetime.now(timezone.utc),
            delivery_mode="platform" if idx_prod < 6 else "hybrid",
            name=pspec["name"],
            slug=pspec["slug"],
            sku=pspec["sku"],
            brand=pspec["brand"],
            short_description=pspec["short_description"],
            description=pspec["description"],
            price=pspec["price"],
            discount_price=pspec["discount_price"],
            is_active=True,
            is_featured=pspec["is_featured"],
            is_trending=pspec["is_trending"],
            is_best_seller=pspec["is_best_seller"],
            rating_avg=pspec["rating_avg"],
            review_count=pspec["review_count"],
            sales_count=pspec["sales_count"],
        )
        db.add(product)
        db.flush()
        counts["products"] += 1

        for idx, url in enumerate(pspec["images"]):
            db.add(
                ProductImage(
                    product_id=product.id,
                    image_url=url,
                    alt_text=pspec["name"],
                    is_primary=(idx == 0),
                    sort_order=idx,
                )
            )

        if pspec["variants"]:
            for vspec in pspec["variants"]:
                variant = ProductVariant(
                    product_id=product.id,
                    sku=vspec["sku"],
                    size=vspec.get("size"),
                    color=vspec.get("color"),
                    color_hex=vspec.get("color_hex"),
                    price_adjustment=vspec.get("price_adjustment", Decimal("0.00")),
                    is_active=True,
                )
                db.add(variant)
                db.flush()
                db.add(
                    Inventory(
                        product_id=product.id,
                        variant_id=variant.id,
                        quantity=vspec["qty"],
                        reserved_quantity=0,
                        low_stock_threshold=5,
                    )
                )
        else:
            db.add(
                Inventory(
                    product_id=product.id,
                    variant_id=None,
                    quantity=pspec.get("default_qty", 15),
                    reserved_quantity=0,
                    low_stock_threshold=5,
                )
            )

    # 5. Shipping Methods
    shipping_specs = [
        {
            "name": "Standard Delivery",
            "description": "Reliable ground shipping (free on orders over $100).",
            "cost": Decimal("7.99"),
            "free_shipping_threshold": Decimal("100.00"),
            "estimated_days": "3-5 business days",
        },
        {
            "name": "Express Delivery",
            "description": "Fast tracked air delivery.",
            "cost": Decimal("16.99"),
            "free_shipping_threshold": None,
            "estimated_days": "1-2 business days",
        },
    ]
    for sspec in shipping_specs:
        existing_ship = db.scalar(select(ShippingMethod).where(ShippingMethod.name == sspec["name"]))
        if not existing_ship:
            db.add(ShippingMethod(**sspec, is_active=True))
            counts["shipping_methods"] += 1

    # 6. Coupons
    now = datetime.now(timezone.utc)
    coupon_specs = [
        {
            "code": "WELCOME10",
            "description": "10% off your first order (up to $50 discount).",
            "discount_type": "percentage",
            "discount_value": Decimal("10.00"),
            "min_order_amount": Decimal("25.00"),
            "max_discount_amount": Decimal("50.00"),
            "usage_limit": 500,
            "valid_from": now - timedelta(days=1),
            "valid_until": now + timedelta(days=365),
        },
        {
            "code": "SAVE20",
            "description": "$20 off orders of $150 or more.",
            "discount_type": "fixed",
            "discount_value": Decimal("20.00"),
            "min_order_amount": Decimal("150.00"),
            "max_discount_amount": None,
            "usage_limit": 200,
            "valid_from": now - timedelta(days=1),
            "valid_until": now + timedelta(days=180),
        },
    ]
    for cdata in coupon_specs:
        existing_coupon = db.scalar(select(Coupon).where(Coupon.code == cdata["code"]))
        if not existing_coupon:
            db.add(Coupon(**cdata, is_active=True))
            counts["coupons"] += 1

    db.commit()
    return counts


def main() -> None:
    """CLI entry point for seeding PostgreSQL."""
    with SessionLocal() as db:
        result = seed_database(db)
        print(f"Seed complete: {result}")


if __name__ == "__main__":
    main()
