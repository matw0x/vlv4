package lab;

import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.Map;
import io.lenses.streamreactor.connect.redis.sink.RedisSinkConnector;
import io.lenses.streamreactor.connect.redis.sink.RedisSinkTask;
import org.apache.kafka.connect.connector.Task;
import org.apache.kafka.connect.data.Struct;
import org.apache.kafka.connect.sink.SinkRecord;
import redis.clients.jedis.Jedis;

/** Lenses Redis Cache поддерживает SET, но не DEL. Сохраняем порядок операций внутри пакета. */
public final class StudentRedisSink extends RedisSinkConnector {
    @Override public Class<? extends Task> taskClass() { return WithDeletes.class; }

    public static final class WithDeletes extends RedisSinkTask {
        private Jedis redis;
        private String prefix;

        @Override public void start(Map<String, String> props) {
            super.start(props);
            prefix = props.get("connect.redis.kcql").split("\\s+")[2]; // INSERT INTO <prefix> ...
            redis = new Jedis(props.get("connect.redis.host"), Integer.parseInt(props.get("connect.redis.port")));
        }

        @Override public void put(Collection<SinkRecord> records) {
            List<SinkRecord> writes = new ArrayList<>();
            for (SinkRecord record : records) {
                if (record.value() != null) {
                    writes.add(record);
                } else {
                    if (!writes.isEmpty()) super.put(writes);
                    writes.clear();
                    redis.del(prefix + ((Struct) record.key()).getString("record_book"));
                }
            }
            if (!writes.isEmpty()) super.put(writes);
        }

        @Override public void stop() {
            if (redis != null) redis.close();
            super.stop();
        }
    }
}
