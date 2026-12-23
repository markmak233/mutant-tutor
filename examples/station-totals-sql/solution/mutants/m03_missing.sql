/* Mutant: Missing totals stay NULL, empty groups give the wrong value. */
SELECT s.id AS id, SUM(r.mm) AS total
FROM stations AS s
LEFT JOIN readings AS r ON r.station_id = s.id
GROUP BY s.id
ORDER BY s.id;
