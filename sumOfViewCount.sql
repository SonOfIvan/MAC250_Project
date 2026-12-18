USE youtube;

SELECT v.channel_id,
       c.channel_name,
       SUM(v.view_count) AS TotalViews
FROM videos v
INNER JOIN channels c ON c.channel_id = v.channel_id
GROUP BY v.channel_id, c.channel_name;
