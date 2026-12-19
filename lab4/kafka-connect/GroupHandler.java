package lab;

import java.util.List;
import java.util.Optional;
import com.mongodb.client.model.*;
import com.mongodb.kafka.connect.sink.MongoSinkTopicConfig;
import com.mongodb.kafka.connect.sink.cdc.CdcHandler;
import com.mongodb.kafka.connect.sink.converter.SinkDocument;
import org.apache.kafka.connect.errors.DataException;
import org.bson.*;
import org.bson.conversions.Bson;

/** Один документ на группу. События двух топиков обновляют разные поля и допускают повторную доставку. */
public final class GroupHandler extends CdcHandler {
    public GroupHandler(MongoSinkTopicConfig config) {
        super(config);
    }

    @Override public Optional<WriteModel<BsonDocument>> handle(SinkDocument doc) {
        BsonDocument event = doc.getValueDoc().orElse(null);
        if (event == null || event.isEmpty()) return Optional.empty();  // tombstone после op=d
        boolean deleted = event.getString("op").getValue().equals("d");
        BsonDocument row = event.getDocument(deleted ? "before" : "after");
        String table = event.getDocument("source").getString("table").getValue();
        UpdateOptions upsert = new UpdateOptions().upsert(true);

        if (table.equals("study_groups")) {
            Bson group = Filters.eq("_id", row.get("id"));
            if (deleted) return Optional.of(new DeleteOneModel<>(group));
            return Optional.of(new UpdateOneModel<>(group, Updates.set("group", row), upsert));
        }
        if (!table.equals("students")) throw new DataException("Unexpected table " + table);

        // Экранирование служебных символов в пути поля MongoDB обратимо.
        String book = row.getString("record_book").getValue();
        String path = "students." + book.replace("~", "~0").replace(".", "~1").replace("$", "~2");
        BsonValue id = row.get("group_id");
        Bson group = Filters.eq("_id", id);
        if (deleted) {
            // До включения FULL в истории ЛР № 4 мог сохраняться только первичный ключ.
            if (id == null || id.isNull() || id.asNumber().intValue() == 0) group = Filters.exists(path);
            return Optional.of(new UpdateOneModel<>(group, Updates.unset(path)));
        }

        // При переводе меняем только два документа. REPLICA IDENTITY FULL даёт прежнюю группу.
        if (event.getString("op").getValue().equals("u") && event.isDocument("before")) {
            BsonValue old = event.getDocument("before").get("group_id");
            if (old != null && !old.isNull() && old.asNumber().intValue() != 0 && !id.equals(old)) {
                BsonDocument move = new BsonDocument("$cond", new BsonArray(List.of(
                    new BsonDocument("$eq", new BsonArray(List.of(new BsonString("$_id"), id))),
                    new BsonDocument("$literal", row), new BsonString("$$REMOVE"))));
                return Optional.of(new UpdateManyModel<>(Filters.in("_id", old, id),
                    List.of(new BsonDocument("$set", new BsonDocument(path, move)))));
            }
        }
        return Optional.of(new UpdateOneModel<>(group, Updates.set(path, row), upsert));
    }
}
