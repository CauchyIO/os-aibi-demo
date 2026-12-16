SELECT event_id, event_name, month_from, month_to, description, entity
FROM story_events
ORDER BY month_from, event_id
