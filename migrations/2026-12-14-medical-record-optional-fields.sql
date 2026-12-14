-- Ejecutar una sola vez en la base Vitalis (MariaDB).
-- Hace opcionales las columnas de datos de las secciones de historia clínica.
-- Conserva IDs, relaciones, firmas, fechas de sistema y columnas autoincrementales.

DROP PROCEDURE IF EXISTS make_medical_record_fields_optional;
DELIMITER //
CREATE PROCEDURE make_medical_record_fields_optional()
BEGIN
    DECLARE finished INT DEFAULT 0;
    DECLARE table_name_value VARCHAR(128);
    DECLARE column_name_value VARCHAR(128);
    DECLARE column_type_value TEXT;
    DECLARE charset_value VARCHAR(64);
    DECLARE collation_value VARCHAR(64);
    DECLARE comment_value TEXT;

    DECLARE optional_columns CURSOR FOR
        SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE,
               CHARACTER_SET_NAME, COLLATION_NAME, COLUMN_COMMENT
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND LEFT(TABLE_NAME, 15) = 'medical_record_'
          AND TABLE_NAME NOT LIKE '%signature%'
          AND TABLE_NAME NOT LIKE '%_img'
          AND COLUMN_NAME NOT IN (
              'id', 'medical_record_id', 'medical_record_data_id',
              'patient_id', 'professional_id', 'created_at', 'updated_at'
          )
          AND IS_NULLABLE = 'NO'
          AND EXTRA NOT LIKE '%auto_increment%'
          AND EXTRA NOT LIKE '%GENERATED%';

    DECLARE CONTINUE HANDLER FOR NOT FOUND SET finished = 1;

    OPEN optional_columns;

    make_optional: LOOP
        FETCH optional_columns INTO table_name_value, column_name_value,
            column_type_value, charset_value, collation_value, comment_value;

        IF finished = 1 THEN
            LEAVE make_optional;
        END IF;

        SET @alter_sql = CONCAT(
            'ALTER TABLE `', REPLACE(table_name_value, '`', '``'),
            '` MODIFY COLUMN `', REPLACE(column_name_value, '`', '``'),
            '` ', column_type_value,
            IF(charset_value IS NULL, '',
                CONCAT(' CHARACTER SET ', charset_value,
                    IF(collation_value IS NULL, '', CONCAT(' COLLATE ', collation_value)))),
            ' NULL DEFAULT NULL COMMENT ', QUOTE(comment_value)
        );

        PREPARE alter_statement FROM @alter_sql;
        EXECUTE alter_statement;
        DEALLOCATE PREPARE alter_statement;
    END LOOP;

    CLOSE optional_columns;
END//
CALL make_medical_record_fields_optional()//
DROP PROCEDURE make_medical_record_fields_optional//
DELIMITER ;
