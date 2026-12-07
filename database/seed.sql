-- ============================================================================
-- NovaMart Multi-Category eCommerce Store - Initial Seed Script
-- ============================================================================
-- Note: For demo user accounts with runtime bcrypt hashes, run:
--   python -m app.utils.seed
-- This SQL script provides idempotent seed data for roles, categories,
-- shipping methods, and promotional coupons.

INSERT INTO roles (name, description) VALUES
    ('customer', 'Standard storefront shopper'),
    ('admin', 'Store administrator with dashboard access')
ON CONFLICT (name) DO NOTHING;

INSERT INTO categories (name, slug, description, image_url, sort_order, is_active) VALUES
    ('Electronics', 'electronics', 'Smart gadgets, audio gear, wearables, and everyday tech essentials.', 'https://images.unsplash.com/photo-1498049794561-7780e7231661?auto=format&fit=crop&w=800&q=80', 1, TRUE),
    ('Fashion & Clothing', 'fashion-clothing', 'Contemporary apparel crafted for comfort and modern everyday style.', 'https://images.unsplash.com/photo-1445205170230-053b83016050?auto=format&fit=crop&w=800&q=80', 2, TRUE),
    ('Home & Kitchen', 'home-kitchen', 'Functional cookware, coffee brewers, and minimalist home upgrades.', 'https://images.unsplash.com/photo-1556911220-bff31c812dba?auto=format&fit=crop&w=800&q=80', 3, TRUE),
    ('Beauty & Personal Care', 'beauty-personal-care', 'Clean skincare, serums, and daily personal care essentials.', 'https://images.unsplash.com/photo-1596462502278-27bfdc403348?auto=format&fit=crop&w=800&q=80', 4, TRUE),
    ('Sports & Fitness', 'sports-fitness', 'Performance training gear, yoga mats, and recovery equipment.', 'https://images.unsplash.com/photo-1517836357463-d25dfeac3438?auto=format&fit=crop&w=800&q=80', 5, TRUE),
    ('Bags & Accessories', 'bags-accessories', 'Commuter backpacks, leather totes, and timeless accessories.', 'https://images.unsplash.com/photo-1553062407-98eeb64c6a62?auto=format&fit=crop&w=800&q=80', 6, TRUE)
ON CONFLICT (slug) DO NOTHING;

INSERT INTO shipping_methods (name, description, cost, free_shipping_threshold, estimated_days, is_active) VALUES
    ('Standard Delivery', 'Reliable ground shipping (free on orders over $100).', 7.99, 100.00, '3-5 business days', TRUE),
    ('Express Delivery', 'Fast tracked air delivery.', 16.99, NULL, '1-2 business days', TRUE)
ON CONFLICT (name) DO NOTHING;

INSERT INTO coupons (code, description, discount_type, discount_value, min_order_amount, max_discount_amount, usage_limit, valid_from, valid_until, is_active) VALUES
    ('WELCOME10', '10% off your first order (up to $50 discount).', 'percentage', 10.00, 25.00, 50.00, 500, NOW() - INTERVAL '1 day', NOW() + INTERVAL '365 days', TRUE),
    ('SAVE20', '$20 off orders of $150 or more.', 'fixed', 20.00, 150.00, NULL, 200, NOW() - INTERVAL '1 day', NOW() + INTERVAL '180 days', TRUE)
ON CONFLICT (code) DO NOTHING;
