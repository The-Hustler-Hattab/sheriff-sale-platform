-- Owner rollback. Disable the API feature and suspend the CronJob first.
BEGIN;
SET LOCAL lock_timeout='3s';
SELECT sheriff_avm_private.choose(NULL::uuid);
COMMIT;
-- No ledger deletion. Original OLS channel, historical predictions and validated values remain intact.
