package lab;

import java.util.List;
import java.util.Optional;
import com.mongodb.client.model.*;
import com.mongodb.kafka.connect.sink.MongoSinkTopicConfig;
import com.mongodb.kafka.connect.sink.cdc.CdcHandler;
import com.mongodb.kafka.connect.sink.converter.SinkDocument;
import org.apache.kafka.connect.errors.DataException;
import org.bson.*;

/**
 * Один иерархический документ: университеты -> институты[] -> кафедры[].
 * События трёх таблиц приходят независимо и в любом порядке (при снимке кафедры раньше институтов),
 * поэтому плоские строки накапливаются в поле source.<таблица>, а вложенная структура universities
 * каждый раз пересобирается из них тем же конвейером обновления. Перенос института и повторная доставка безопасны.
 */
public final class OrgHandler extends CdcHandler {
    private static final String ROOT = "structure";

    private static final BsonDocument REBUILD = BsonDocument.parse(
        "{\"$set\": {\"universities\": {\"$map\": {\"input\": {\"$ifNull\": [\"$source.universities\", "
        + "[]]}, \"as\": \"u\", \"in\": {\"$mergeObjects\": [\"$$u\", {\"institutes\": {\"$map\": "
        + "{\"input\": {\"$filter\": {\"input\": {\"$ifNull\": [\"$source.institutes\", []]}, \"as\": "
        + "\"i\", \"cond\": {\"$eq\": [\"$$i.university_id\", \"$$u.id\"]}}}, \"as\": \"n\", \"in\": "
        + "{\"$mergeObjects\": [\"$$n\", {\"departments\": {\"$filter\": {\"input\": {\"$ifNull\": "
        + "[\"$source.departments\", []]}, \"as\": \"d\", \"cond\": {\"$eq\": [\"$$d.institute_id\", "
        + "\"$$n.id\"]}}}}]}}}}]}}}}}");

    public OrgHandler(MongoSinkTopicConfig config) {
        super(config);
    }

    @Override public Optional<WriteModel<BsonDocument>> handle(SinkDocument doc) {
        BsonDocument event = doc.getValueDoc().orElse(null);
        if (event == null || event.isEmpty()) return Optional.empty();  // tombstone после op=d
        boolean deleted = event.getString("op").getValue().equals("d");
        BsonDocument row = event.getDocument(deleted ? "before" : "after");
        String table = event.getDocument("source").getString("table").getValue();
        if (!table.equals("universities") && !table.equals("institutes") && !table.equals("departments"))
            throw new DataException("Unexpected table " + table);

        // source.<таблица> = (строки без этого id) [+ новая строка], по возрастанию id
        String path = "source." + table;
        BsonDocument keep = new BsonDocument("$filter", new BsonDocument()
            .append("input", new BsonDocument("$ifNull", new BsonArray(List.of(new BsonString("$" + path), new BsonArray()))))
            .append("as", new BsonString("x"))
            .append("cond", new BsonDocument("$ne", new BsonArray(List.of(
                new BsonString("$$x.id"), new BsonDocument("$literal", row.get("id")))))));
        BsonValue rows = keep;
        if (!deleted) {
            rows = new BsonDocument("$concatArrays", new BsonArray(List.of(
                keep, new BsonArray(List.of(new BsonDocument("$literal", row))))));
        }
        BsonDocument sorted = new BsonDocument("$sortArray",
            new BsonDocument("input", rows).append("sortBy", new BsonDocument("id", new BsonInt32(1))));
        BsonDocument store = new BsonDocument("$set", new BsonDocument(path, sorted));

        return Optional.of(new UpdateOneModel<>(Filters.eq("_id", ROOT), List.of(store, REBUILD),
            new UpdateOptions().upsert(true)));
    }
}
