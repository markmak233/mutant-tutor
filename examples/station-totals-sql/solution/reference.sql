/* Keep stations without readings and turn a missing total into zero. */
SELECT s.id AS id, COALESCE(SUM(r.mm), 0) AS total
FROM stations AS s
LEFT JOIN readings AS r ON r.station_id = s.id
GROUP BY s.id
ORDER BY s.id;
