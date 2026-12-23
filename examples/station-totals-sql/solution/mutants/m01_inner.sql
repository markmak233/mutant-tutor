/* Mutant: Only matching stations survive, stations without readings disappear. */
SELECT s.id AS id, COALESCE(SUM(r.mm), 0) AS total
FROM stations AS s
INNER JOIN readings AS r ON r.station_id = s.id
GROUP BY s.id
ORDER BY s.id;
