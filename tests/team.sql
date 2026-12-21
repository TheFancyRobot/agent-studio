SET plpgsql.check_asserts = on;
SELECT version();
SELECT studio.create_organization('north');
SELECT studio.create_organization('south');
INSERT INTO studio.projects VALUES ('north','demo'), ('south','demo'), ('north','other');
INSERT INTO studio.environments VALUES ('north','demo','dev'), ('south','demo','dev'),
    ('north','demo','prod'), ('north','other','dev');
INSERT INTO studio.principals (org, id, kind) VALUES
    ('north', '00000000-0000-0000-0000-000000000001', 'user'),
    ('north', '00000000-0000-0000-0000-000000000002', 'service'),
    ('south', '00000000-0000-0000-0000-000000000002', 'service');
INSERT INTO studio.roles VALUES ('north','ci','{run.start}'), ('south','ci','{evidence.share}');
INSERT INTO studio.grants VALUES
    ('north','00000000-0000-0000-0000-000000000001','reviewer','demo',NULL),
    ('north','00000000-0000-0000-0000-000000000001','viewer',NULL,NULL),
    ('north','00000000-0000-0000-0000-000000000002','ci','demo','dev'),
    ('south','00000000-0000-0000-0000-000000000002','ci','demo','dev');

DO $$
DECLARE
    person uuid := '00000000-0000-0000-0000-000000000001';
    bot uuid := '00000000-0000-0000-0000-000000000002';
BEGIN
    ASSERT studio.allowed(person, 'north','demo','prod','evaluation.grade');
    ASSERT studio.allowed(person, 'north','other','dev','project.read');
    ASSERT NOT studio.allowed(person, 'north','other','dev','evaluation.grade');
    ASSERT NOT studio.allowed(person, 'north','demo','dev','run.start');
    ASSERT NOT studio.allowed(person, 'north','demo','ghost','project.read');
    ASSERT NOT studio.allowed(person, 'north',NULL,'dev','project.read');
    ASSERT NOT studio.allowed(person, 'north','demo','dev','unknown');
    ASSERT NOT studio.allowed(person, 'south','demo','dev','project.read');
    ASSERT studio.allowed(bot, 'south','demo','dev','evidence.share');
    ASSERT NOT studio.allowed(bot, 'south','demo','dev','run.start');
    ASSERT NOT studio.allowed(bot, 'north','demo','dev','evidence.share');
    ASSERT NOT studio.allowed(bot, 'north','demo','prod','run.start');
    ASSERT NOT studio.allowed(bot, 'north','other','dev','run.start');
    BEGIN
        INSERT INTO studio.grants VALUES ('south',person,'admin',NULL,NULL);
        RAISE EXCEPTION 'foreign principal accepted';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO studio.grants VALUES ('north',person,'admin',NULL,'dev');
        RAISE EXCEPTION 'environment without project accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO studio.grants VALUES ('south',bot,'admin','other','dev');
        RAISE EXCEPTION 'foreign project accepted';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    INSERT INTO studio.grants VALUES ('north',person,'admin','other','dev');
    ASSERT studio.allowed(person, 'north','other','dev','access.manage');
    ASSERT NOT studio.allowed(person, 'north','demo','dev','access.manage');
    UPDATE studio.roles SET permissions = '{}' WHERE org = 'south' AND role = 'ci';
    ASSERT NOT studio.allowed(bot, 'south','demo','dev','evidence.share');
    ASSERT studio.allowed(bot, 'north','demo','dev','run.start');
    UPDATE studio.roles SET permissions = '{evidence.share}' WHERE org = 'south' AND role = 'ci';
    UPDATE studio.principals SET disabled = true WHERE org = 'north' AND id = bot;
    ASSERT NOT studio.allowed(bot, 'north','demo','dev','run.start');
    ASSERT studio.allowed(bot, 'south','demo','dev','evidence.share');
    UPDATE studio.principals SET disabled = false WHERE org = 'north' AND id = bot;
    ASSERT studio.allowed(bot, 'north','demo','dev','run.start');
    DELETE FROM studio.grants WHERE org = 'north' AND role = 'reviewer';
    ASSERT NOT studio.allowed(person, 'north','demo','dev','evaluation.grade');
    ASSERT studio.allowed(person, 'north','demo','dev','project.read');
END $$;

GRANT USAGE ON SCHEMA studio TO checker;
GRANT EXECUTE ON FUNCTION studio.service_allowed TO checker;

DO $$
BEGIN
    ASSERT EXISTS (
        SELECT FROM studio.access_history
        WHERE login = 'provisioner' AND relation = 'principals' AND operation = 'UPDATE'
          AND previous @> '{"org":"north","disabled":false}'
          AND replacement @> '{"org":"north","disabled":true}'
    );
    ASSERT EXISTS (
        SELECT FROM studio.access_history
        WHERE relation = 'grants' AND operation = 'DELETE' AND replacement IS NULL
          AND previous @> '{"org":"north","role":"reviewer","project":"demo"}'
    );
    ASSERT EXISTS (
        SELECT FROM studio.access_history
        WHERE relation = 'roles' AND operation = 'INSERT' AND previous IS NULL
          AND replacement @> '{"org":"north","role":"ci","permissions":["run.start"]}'
    );
    ASSERT NOT EXISTS (
        SELECT FROM studio.access_history
        WHERE relation = 'grants' AND replacement @> '{"org":"south","role":"admin"}'
    );
END $$;

-- Fixed synthetic fingerprints exercise the internal decision boundary only.
DO $$
DECLARE
    bot uuid := '00000000-0000-0000-0000-000000000002';
    valid_until timestamptz := statement_timestamp() + interval '1 hour';
BEGIN
    BEGIN
        INSERT INTO studio.service_keys (org, principal, digest, expires_at)
        VALUES ('north','00000000-0000-0000-0000-000000000001',sha256('user'),valid_until);
        RAISE EXCEPTION 'service key issued to a user';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    INSERT INTO studio.service_keys (org, principal, digest, expires_at) VALUES
        ('north',bot,sha256('first'),valid_until),
        ('north',bot,sha256('replacement'),valid_until),
        ('north',bot,sha256('expired'),statement_timestamp());
    ASSERT studio.service_allowed(sha256('first'),'north','demo','dev','run.start');
    ASSERT NOT studio.service_allowed(sha256('first'),'south','demo','dev','evidence.share');
    ASSERT NOT studio.service_allowed(sha256('first'),'north','demo','prod','run.start');
    ASSERT NOT studio.service_allowed(sha256('unknown'),'north','demo','dev','run.start');
    ASSERT NOT studio.service_allowed(sha256('expired'),'north','demo','dev','run.start');
    UPDATE studio.service_keys SET revoked_at = clock_timestamp() WHERE digest = sha256('first');
    ASSERT NOT studio.service_allowed(sha256('first'),'north','demo','dev','run.start');
    ASSERT studio.service_allowed(sha256('replacement'),'north','demo','dev','run.start');
    UPDATE studio.principals SET disabled = true WHERE org = 'north' AND id = bot;
    ASSERT NOT studio.service_allowed(sha256('replacement'),'north','demo','dev','run.start');
    UPDATE studio.principals SET disabled = false WHERE org = 'north' AND id = bot;
    ASSERT NOT studio.service_allowed(sha256('first'),'north','demo','dev','run.start');
    ASSERT EXISTS (
        SELECT FROM studio.access_history WHERE relation = 'service_keys' AND operation = 'UPDATE'
          AND previous->>'revoked_at' IS NULL AND replacement->>'revoked_at' IS NOT NULL
    );
    ASSERT NOT EXISTS (
        SELECT FROM studio.access_history WHERE previous ? 'digest' OR replacement ? 'digest'
    );
END $$;
