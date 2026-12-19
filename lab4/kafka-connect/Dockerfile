# Kafka Connect с плагинами: Debezium PostgreSQL (источник), Elasticsearch Sink, Redis Sink (Lenses stream-reactor)
FROM confluentinc/cp-kafka-connect:7.6.1
RUN confluent-hub install --no-prompt debezium/debezium-connector-postgresql:2.5.4 \
 && confluent-hub install --no-prompt confluentinc/kafka-connect-elasticsearch:14.1.2
RUN cd /usr/share/confluent-hub-components \
 && curl -sSL -o redis.zip https://github.com/lensesio/stream-reactor/releases/download/10.0.5/kafka-connect-redis-10.0.5.zip \
 && jar xf redis.zip && rm redis.zip

# Версии для Java 11 в CP 7.6.1. Каждый коннектор находится в своём каталоге плагинов.
WORKDIR /usr/share/confluent-hub-components
RUN mkdir neo4j mongo \
 && curl -fsSL --retry 3 https://github.com/neo4j/neo4j-kafka-connector/releases/download/5.1.19/neo4j-kafka-connect-5.1.19.jar -o neo4j/neo.jar \
 && curl -fsSL --retry 3 https://repo.maven.apache.org/maven2/org/mongodb/kafka/mongo-kafka-connect/1.15.0/mongo-kafka-connect-1.15.0-all.jar -o mongo/mongo.jar \
 && echo '0e557923709c0a6b0d1ac6adb2fa4e9bc2a0de50e80bccc4b3f30804933c9447  neo4j/neo.jar' | sha256sum -c - \
 && echo '0924eb7719443fcc3cea132330478535431432959e6602946cdb788fa24b00f6  mongo/mongo.jar' | sha256sum -c -
COPY *.java /tmp/src/
RUN javac -encoding UTF-8 -cp 'mongo/*:kafka-connect-redis-10.0.5/*:/usr/share/java/kafka/*' -d /tmp/classes /tmp/src/*.java \
 && jar cf mongo/group-handler.jar -C /tmp/classes lab/GroupHandler.class -C /tmp/classes lab/OrgHandler.class \
 && mkdir composite-key && jar cf composite-key/key.jar -C /tmp/classes lab/CompositeKey.class \
 && cd /tmp/classes && jar cf /usr/share/confluent-hub-components/kafka-connect-redis-10.0.5/deletes.jar lab/StudentRedisSink*.class
WORKDIR /home/appuser
