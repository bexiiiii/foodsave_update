-- "Как найти": entrance, floor, flat, intercom, sign — shown to customers after a pickup booking.
ALTER TABLE stores ADD COLUMN IF NOT EXISTS pickup_instructions VARCHAR(500);
