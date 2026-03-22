USE guide_for_nepal;

-- Core Django auth users
SELECT id, username, email, first_name, last_name, is_staff, is_superuser
FROM auth_user
ORDER BY id;

-- Django user profiles linked to auth_user
SELECT
    p.id,
    p.user_id,
    u.username,
    u.email,
    p.travel_style,
    p.created_at,
    p.updated_at
FROM web_userprofile AS p
JOIN auth_user AS u ON u.id = p.user_id
ORDER BY p.id;

-- Destination directory data from the Django app
SELECT
    id,
    slug,
    name,
    province,
    district,
    category,
    difficulty,
    typical_duration
FROM web_destination
ORDER BY name;

-- Budget records linked back to users and destinations
SELECT
    b.id,
    u.username,
    d.name AS destination_name,
    b.duration_days,
    b.travel_style,
    b.estimated_total_npr,
    b.created_at
FROM web_budgetestimate AS b
LEFT JOIN auth_user AS u ON u.id = b.user_id
LEFT JOIN web_destination AS d ON d.id = b.destination_id
ORDER BY b.created_at DESC;

-- Route planning history
SELECT
    r.id,
    u.username,
    r.origin,
    r.destination,
    r.created_at
FROM web_routesearch AS r
JOIN auth_user AS u ON u.id = r.user_id
ORDER BY r.created_at DESC;

-- Weather lookup history
SELECT
    w.id,
    u.username,
    w.city,
    w.created_at
FROM web_weatherlookup AS w
JOIN auth_user AS u ON u.id = w.user_id
ORDER BY w.created_at DESC;

-- Quick counts to verify Django and MySQL stay in sync
SELECT 'auth_user' AS table_name, COUNT(*) AS row_count FROM auth_user
UNION ALL
SELECT 'web_userprofile', COUNT(*) FROM web_userprofile
UNION ALL
SELECT 'web_destination', COUNT(*) FROM web_destination
UNION ALL
SELECT 'web_budgetestimate', COUNT(*) FROM web_budgetestimate
UNION ALL
SELECT 'web_routesearch', COUNT(*) FROM web_routesearch
UNION ALL
SELECT 'web_weatherlookup', COUNT(*) FROM web_weatherlookup;
