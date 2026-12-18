-- =======================================
--Core Application Queries
--========================================
--========================================
-- Total views generated per channel.

SELECT c.channel_name, SUM(v.view_count) AS TotalViewsChannel
FROM channels c
INNER JOIN videos v ON c.channel_id = v.channel_id --LEFT JOIN to return channels without views.
GROUP BY c.channel_id, c.channel_name 


--========================================
-- Average video duration for each specific creator. in seconds

SELECT c.channel_name, AVG(v.duration) AS AVRVideoDuration
FROM channels c
INNER JOIN videos v ON c.channel_id = v.channel_id --LEFT JOIN to return channels without videos.
GROUP BY c.channel_id

--========================================
--Number of videos uploaded in a specific month.

SELECT COUNT(v.video_id) as VideosUploaded
FROM videos v WHERE v.created_at LIKE "2026-03%"

--========================================
