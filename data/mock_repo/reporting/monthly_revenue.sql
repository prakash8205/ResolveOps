-- Monthly revenue report
SELECT date_trunc('month', o.created_at) AS month,
       SUM(ol.amount)                     AS gross,
       SUM(r.amount)                      AS refunds      -- duplicated once per order line
FROM orders o
JOIN order_lines ol ON ol.order_id = o.id
LEFT JOIN refunds r ON r.order_id = o.id
GROUP BY 1;
