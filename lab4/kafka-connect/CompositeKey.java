package lab;

import java.util.Map;
import org.apache.kafka.common.config.ConfigDef;
import org.apache.kafka.connect.connector.ConnectRecord;
import org.apache.kafka.connect.data.Schema;
import org.apache.kafka.connect.data.Values;
import org.apache.kafka.connect.transforms.Transformation;

/** Для составных PK используем все поля ключа, в том числе у tombstone без значения. */
public final class CompositeKey<R extends ConnectRecord<R>> implements Transformation<R> {
    @Override public R apply(R record) {
        String id = Values.convertToString(record.keySchema(), record.key());
        return record.newRecord(record.topic(), record.kafkaPartition(), Schema.STRING_SCHEMA, id,
                                record.valueSchema(), record.value(), record.timestamp(), record.headers());
    }

    @Override public ConfigDef config() { return new ConfigDef(); }
    @Override public void configure(Map<String, ?> props) {}
    @Override public void close() {}
}
