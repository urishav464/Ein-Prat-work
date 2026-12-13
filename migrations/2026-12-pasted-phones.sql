-- 13.12.2026 — two closed speakers' phone boxes hold a pasted stretch of the
-- Streamlit workfile (#04 lesson_speakers 28, #09 lesson_speakers 39: 1,433 and
-- 1,835 characters), and the shared index copied each into the speaker's contact
-- (speakers 70, 81) when it was empty. v2 showed the whole stretch as one huge
-- 📞 link under the closed speaker. Each one starts with the speaker's number and
-- holds no other number: keep that number, in the evening and in the index.
--
-- Run once in the Supabase SQL Editor. Safe to run again: a cleaned value is
-- 16 characters and the guard skips it. The last SELECT should show four rows of 16.
-- Since app.py's phone boxes are max_chars=40 — the limit v2's doors already had.

UPDATE lesson_speakers
   SET phone = substring(phone from '^\s*(\+?[0-9][0-9 ()-]{5,}[0-9])')
 WHERE id IN (28, 39) AND length(phone) > 40
   AND phone ~ '^\s*\+?[0-9][0-9 ()-]{5,}[0-9]';

UPDATE speakers
   SET contact = substring(contact from '^\s*(\+?[0-9][0-9 ()-]{5,}[0-9])')
 WHERE id IN (70, 81) AND length(contact) > 40
   AND contact ~ '^\s*\+?[0-9][0-9 ()-]{5,}[0-9]';

SELECT 'lesson_speakers' AS t, id, length(phone) AS len FROM lesson_speakers WHERE id IN (28, 39)
UNION ALL
SELECT 'speakers', id, length(contact) FROM speakers WHERE id IN (70, 81);
