# Kafka Connect с плагинами: Debezium PostgreSQL (источник), Elasticsearch Sink, Redis Sink (Lenses stream-reactor)
FROM confluentinc/cp-kafka-connect:7.6.1
RUN confluent-hub install --no-prompt debezium/debezium-connector-postgresql:2.5.4 \
 && confluent-hub install --no-prompt confluentinc/kafka-connect-elasticsearch:14.1.2
RUN cd /usr/share/confluent-hub-components \
 && curl -sSL -o redis.zip https://github.com/lensesio/stream-reactor/releases/download/10.0.5/kafka-connect-redis-10.0.5.zip \
 && jar xf redis.zip && rm redis.zip
