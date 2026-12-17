FROM apache/spark:3.5.4-python3

USER root
RUN pip install --no-cache-dir psycopg2-binary==2.9.10

# Pre-fetch Spark Kafka SQL connector JARs so streaming starts cleanly offline/without runtime Ivy latency
ARG SPARK_KAFKA_VER=3.5.4
ARG KAFKA_CLIENTS_VER=3.5.1
RUN curl -fL "https://repo1.maven.org/maven2/org/apache/spark/spark-sql-kafka-0-10_2.12/${SPARK_KAFKA_VER}/spark-sql-kafka-0-10_2.12-${SPARK_KAFKA_VER}.jar" \
      -o /opt/spark/jars/spark-sql-kafka-0-10_2.12-${SPARK_KAFKA_VER}.jar && \
    curl -fL "https://repo1.maven.org/maven2/org/apache/spark/spark-token-provider-kafka-0-10_2.12/${SPARK_KAFKA_VER}/spark-token-provider-kafka-0-10_2.12-${SPARK_KAFKA_VER}.jar" \
      -o /opt/spark/jars/spark-token-provider-kafka-0-10_2.12-${SPARK_KAFKA_VER}.jar && \
    curl -fL "https://repo1.maven.org/maven2/org/apache/kafka/kafka-clients/${KAFKA_CLIENTS_VER}/kafka-clients-${KAFKA_CLIENTS_VER}.jar" \
      -o /opt/spark/jars/kafka-clients-${KAFKA_CLIENTS_VER}.jar && \
    curl -fL "https://repo1.maven.org/maven2/org/apache/commons/commons-pool2/2.11.1/commons-pool2-2.11.1.jar" \
      -o /opt/spark/jars/commons-pool2-2.11.1.jar && \
    mkdir -p /opt/magnitara/checkpoints && chown -R spark:spark /opt/magnitara/checkpoints

USER spark
WORKDIR /opt/magnitara
