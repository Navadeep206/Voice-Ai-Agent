-- Synthetic, repeatable demo data for the assignment prototype.
-- Run after postgres.sql. All people and contact references are fictional.
-- Seed all demo visits, slots, and bookings for tomorrow in the database's
-- local calendar date. The CLI can override this with SHRAMII_SERVICE_DATE.
BEGIN;

INSERT INTO customers (customer_id, display_name, contact_ref) VALUES
    ('10000000-0000-4000-8000-000000000001', 'Aarav Demo', 'demo-customer-001'),
    ('10000000-0000-4000-8000-000000000002', 'Diya Demo', 'demo-customer-002'),
    ('10000000-0000-4000-8000-000000000003', 'Kabir Demo', 'demo-customer-003'),
    ('10000000-0000-4000-8000-000000000004', 'Mira Demo', 'demo-customer-004'),
    ('10000000-0000-4000-8000-000000000005', 'Neel Demo', 'demo-customer-005'),
    ('10000000-0000-4000-8000-000000000006', 'Riya Demo', 'demo-customer-006'),
    ('10000000-0000-4000-8000-000000000007', 'Vihaan Demo', 'demo-customer-007'),
    ('10000000-0000-4000-8000-000000000008', 'Anaya Demo', 'demo-customer-008'),
    ('10000000-0000-4000-8000-000000000009', 'Ishaan Demo', 'demo-customer-009'),
    ('10000000-0000-4000-8000-000000000010', 'Tara Demo', 'demo-customer-010')
ON CONFLICT (customer_id) DO NOTHING;

INSERT INTO technicians (technician_id, display_name) VALUES
    ('20000000-0000-4000-8000-000000000001', 'Tech One'),
    ('20000000-0000-4000-8000-000000000002', 'Tech Two'),
    ('20000000-0000-4000-8000-000000000003', 'Tech Three')
ON CONFLICT (technician_id) DO NOTHING;

-- Remove only the known demo assignment rows before moving their parent visit
-- and slot dates. Their fixture assignments are recreated below in this same
-- transaction, satisfying the composite foreign keys during date rollover.
CREATE TEMP TABLE demo_seed_assignment_status ON COMMIT DROP AS
SELECT assignment_id, status
FROM schedule_assignments
WHERE assignment_id IN (
    '50000000-0000-4000-8000-000000000001',
    '50000000-0000-4000-8000-000000000002',
    '50000000-0000-4000-8000-000000000003',
    '50000000-0000-4000-8000-000000000004',
    '50000000-0000-4000-8000-000000000005',
    '50000000-0000-4000-8000-000000000006'
);
DELETE FROM schedule_assignments
WHERE assignment_id IN (
    '50000000-0000-4000-8000-000000000001',
    '50000000-0000-4000-8000-000000000002',
    '50000000-0000-4000-8000-000000000003',
    '50000000-0000-4000-8000-000000000004',
    '50000000-0000-4000-8000-000000000005',
    '50000000-0000-4000-8000-000000000006'
);

INSERT INTO visits (visit_id, customer_id, service_date, status, appliance_type) VALUES
    ('30000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000001', (CURRENT_DATE + 1), 'confirmed', 'refrigerator'),
    ('30000000-0000-4000-8000-000000000002', '10000000-0000-4000-8000-000000000002', (CURRENT_DATE + 1), 'scheduled', 'washing machine'),
    ('30000000-0000-4000-8000-000000000003', '10000000-0000-4000-8000-000000000003', (CURRENT_DATE + 1), 'reschedule_requested', 'air conditioner'),
    ('30000000-0000-4000-8000-000000000004', '10000000-0000-4000-8000-000000000004', (CURRENT_DATE + 1), 'confirmed', 'microwave'),
    ('30000000-0000-4000-8000-000000000005', '10000000-0000-4000-8000-000000000005', (CURRENT_DATE + 1), 'scheduled', 'refrigerator'),
    ('30000000-0000-4000-8000-000000000006', '10000000-0000-4000-8000-000000000006', (CURRENT_DATE + 1), 'confirmed', 'water purifier'),
    ('30000000-0000-4000-8000-000000000007', '10000000-0000-4000-8000-000000000007', (CURRENT_DATE + 1), 'reschedule_requested', 'washing machine'),
    ('30000000-0000-4000-8000-000000000008', '10000000-0000-4000-8000-000000000008', (CURRENT_DATE + 1), 'scheduled', 'air conditioner'),
    ('30000000-0000-4000-8000-000000000009', '10000000-0000-4000-8000-000000000009', (CURRENT_DATE + 1), 'confirmed', 'dishwasher'),
    ('30000000-0000-4000-8000-000000000010', '10000000-0000-4000-8000-000000000010', (CURRENT_DATE + 1), 'scheduled', 'refrigerator')
ON CONFLICT (visit_id) DO UPDATE
SET service_date = EXCLUDED.service_date,
    appliance_type = EXCLUDED.appliance_type;

INSERT INTO service_slots
    (service_slot_id, technician_id, service_date, slot_code, starts_at, ends_at) VALUES
    ('40000000-0000-4000-8000-000000000001', '20000000-0000-4000-8000-000000000001', (CURRENT_DATE + 1), 'morning-1', TIME '09:00', TIME '10:00'),
    ('40000000-0000-4000-8000-000000000002', '20000000-0000-4000-8000-000000000001', (CURRENT_DATE + 1), 'morning-2', TIME '10:00', TIME '11:00'),
    ('40000000-0000-4000-8000-000000000003', '20000000-0000-4000-8000-000000000001', (CURRENT_DATE + 1), 'afternoon-1', TIME '13:00', TIME '14:00'),
    ('40000000-0000-4000-8000-000000000004', '20000000-0000-4000-8000-000000000001', (CURRENT_DATE + 1), 'afternoon-2', TIME '14:00', TIME '15:00'),
    ('40000000-0000-4000-8000-000000000005', '20000000-0000-4000-8000-000000000002', (CURRENT_DATE + 1), 'morning-1', TIME '09:00', TIME '10:00'),
    ('40000000-0000-4000-8000-000000000006', '20000000-0000-4000-8000-000000000002', (CURRENT_DATE + 1), 'morning-2', TIME '10:00', TIME '11:00'),
    ('40000000-0000-4000-8000-000000000007', '20000000-0000-4000-8000-000000000002', (CURRENT_DATE + 1), 'afternoon-1', TIME '13:00', TIME '14:00'),
    ('40000000-0000-4000-8000-000000000008', '20000000-0000-4000-8000-000000000002', (CURRENT_DATE + 1), 'afternoon-2', TIME '14:00', TIME '15:00'),
    ('40000000-0000-4000-8000-000000000009', '20000000-0000-4000-8000-000000000003', (CURRENT_DATE + 1), 'morning-1', TIME '09:00', TIME '10:00'),
    ('40000000-0000-4000-8000-000000000010', '20000000-0000-4000-8000-000000000003', (CURRENT_DATE + 1), 'morning-2', TIME '10:00', TIME '11:00'),
    ('40000000-0000-4000-8000-000000000011', '20000000-0000-4000-8000-000000000003', (CURRENT_DATE + 1), 'afternoon-1', TIME '13:00', TIME '14:00'),
    ('40000000-0000-4000-8000-000000000012', '20000000-0000-4000-8000-000000000003', (CURRENT_DATE + 1), 'afternoon-2', TIME '14:00', TIME '15:00')
ON CONFLICT (service_slot_id) DO UPDATE
SET service_date = EXCLUDED.service_date,
    starts_at = EXCLUDED.starts_at,
    ends_at = EXCLUDED.ends_at;

INSERT INTO schedule_assignments
    (assignment_id, visit_id, service_slot_id, service_date, status)
SELECT seed.assignment_id, seed.visit_id, seed.service_slot_id,
       (CURRENT_DATE + 1), COALESCE(previous.status, 'booked')
FROM (VALUES
    ('50000000-0000-4000-8000-000000000001'::uuid, '30000000-0000-4000-8000-000000000001'::uuid, '40000000-0000-4000-8000-000000000001'::uuid),
    ('50000000-0000-4000-8000-000000000002'::uuid, '30000000-0000-4000-8000-000000000002'::uuid, '40000000-0000-4000-8000-000000000005'::uuid),
    ('50000000-0000-4000-8000-000000000003'::uuid, '30000000-0000-4000-8000-000000000004'::uuid, '40000000-0000-4000-8000-000000000009'::uuid),
    ('50000000-0000-4000-8000-000000000004'::uuid, '30000000-0000-4000-8000-000000000005'::uuid, '40000000-0000-4000-8000-000000000002'::uuid),
    ('50000000-0000-4000-8000-000000000005'::uuid, '30000000-0000-4000-8000-000000000006'::uuid, '40000000-0000-4000-8000-000000000006'::uuid),
    ('50000000-0000-4000-8000-000000000006'::uuid, '30000000-0000-4000-8000-000000000009'::uuid, '40000000-0000-4000-8000-000000000010'::uuid)
) AS seed(assignment_id, visit_id, service_slot_id)
LEFT JOIN demo_seed_assignment_status AS previous USING (assignment_id)
ON CONFLICT (assignment_id) DO UPDATE
SET service_slot_id = EXCLUDED.service_slot_id,
    service_date = EXCLUDED.service_date;

INSERT INTO waiting_list_entries
    (waiting_entry_id, customer_id, service_date, priority, status) VALUES
    ('60000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000003', (CURRENT_DATE + 1), 0, 'waiting'),
    ('60000000-0000-4000-8000-000000000002', '10000000-0000-4000-8000-000000000007', (CURRENT_DATE + 1), 1, 'waiting'),
    ('60000000-0000-4000-8000-000000000003', '10000000-0000-4000-8000-000000000008', (CURRENT_DATE + 1), 2, 'waiting'),
    ('60000000-0000-4000-8000-000000000004', '10000000-0000-4000-8000-000000000010', (CURRENT_DATE + 1), 3, 'waiting')
ON CONFLICT (waiting_entry_id) DO UPDATE
SET service_date = EXCLUDED.service_date;

COMMIT;
