WITH debits AS (
    SELECT transaction_number, booked_on, description, debit,
           upper(regexp_replace(kind, '^[[:space:]]+|[[:space:]]+$', '', 'g')) AS kind,
           lower(regexp_replace(category, '^[[:space:]]+|[[:space:]]+$', '', 'g')) AS category,
           lower(btrim(regexp_replace(description, '[[:space:]]+', ' ', 'g'))) AS merchant_key
    FROM transactions
    WHERE dataset_id = %(dataset_id)s AND booked_on <= %(as_of)s AND debit > 0
), payment_history AS (
    SELECT *,
           lag(booked_on) OVER payment_order AS previous_date,
           lag(booked_on, 2) OVER payment_order AS first_date,
           lag(debit) OVER payment_order AS previous_amount,
           lag(debit, 2) OVER payment_order AS first_amount,
           max(booked_on) OVER (PARTITION BY merchant_key, kind) AS last_seen
    FROM debits
    WHERE kind IN ('DD', 'D/D', 'SO', 'DEB', 'BP')
      AND category NOT IN ('savings', 'investment', 'account transfer', 'cash')
    WINDOW payment_order AS (
        PARTITION BY merchant_key, kind
        ORDER BY booked_on, transaction_number DESC
    )
), latest_matches AS (
    -- Keep the newest match for each merchant and transaction type.
    SELECT DISTINCT ON (merchant_key, kind) transaction_number, merchant_key, description, kind, booked_on, debit,
           first_date, first_amount, previous_date, previous_amount, last_seen,
           -- An increase can still be relevant when the next bill stays flat.
           CASE WHEN debit <> previous_amount THEN debit - previous_amount
                ELSE previous_amount - first_amount END AS amount_change,
           CASE WHEN debit <> previous_amount THEN booked_on
                ELSE previous_date END AS change_date
    FROM payment_history
    -- Two consecutive gaps give us three payments to compare.
    WHERE booked_on - previous_date BETWEEN 25 AND 35
      AND previous_date - first_date BETWEEN 25 AND 35
      AND date_trunc('month', booked_on) <> date_trunc('month', previous_date)
      AND date_trunc('month', previous_date) <> date_trunc('month', first_date)
      AND booked_on >= %(as_of)s::date - 75
    ORDER BY merchant_key, kind, booked_on DESC, transaction_number
)
-- Sort the selected matches by date after picking one per group.
SELECT * FROM latest_matches
ORDER BY booked_on DESC, description, transaction_number;
