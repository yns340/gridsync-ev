-- Her geliştirici kendi PostgreSQL rolüyle çalıştırır. Yönetici yetkisi gerekmez.
DO $access$
DECLARE
    teammate name;
    obj record;
BEGIN
    CASE current_user
        WHEN 'gridsync_kerem' THEN teammate := 'gridsync_yunus';
        WHEN 'gridsync_yunus' THEN teammate := 'gridsync_kerem';
        ELSE RAISE EXCEPTION 'Bu işlem yalnızca GridSync geliştirici rolleri içindir';
    END CASE;

    IF NOT has_schema_privilege(current_user, 'gridsync', 'USAGE')
       OR NOT has_schema_privilege(current_user, 'gridsync', 'CREATE') THEN
        RAISE EXCEPTION 'gridsync şemasında USAGE ve CREATE gerekli';
    END IF;

    -- Varsayılan izinler sadece bu rolün bundan sonra oluşturacağı nesnelere uygulanır.
    EXECUTE format(
        'ALTER DEFAULT PRIVILEGES IN SCHEMA gridsync
         GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO %I', teammate);
    EXECUTE format(
        'ALTER DEFAULT PRIVILEGES IN SCHEMA gridsync
         GRANT USAGE ON SEQUENCES TO %I', teammate);

    -- Daha önce oluşturulan nesnelerde de sadece kendi tablolarımızı ve
    -- sıra numarası üreteçlerimizi paylaşırız. Sahiplik değişmez.
    FOR obj IN
        SELECT relname, relkind FROM pg_catalog.pg_class
        WHERE relnamespace = 'gridsync'::regnamespace
          AND relowner = current_user::regrole
          AND relkind IN ('r', 'p', 'S')
    LOOP
        IF obj.relkind = 'S' THEN
            EXECUTE format('GRANT USAGE ON SEQUENCE gridsync.%I TO %I',
                           obj.relname, teammate);
        ELSE
            EXECUTE format(
                'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE gridsync.%I TO %I',
                obj.relname, teammate);
        END IF;
    END LOOP;
END;
$access$;
