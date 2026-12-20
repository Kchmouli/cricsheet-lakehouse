from pathlib import Path
import os


def session():
    from pyspark.sql import SparkSession

    builder = (SparkSession.builder.master("local[2]")
               .appName("cricsheet-lakehouse")
               # Each Bronze row contains a complete match, sometimes thousands of balls.
               .config("spark.sql.parquet.columnarReaderBatchSize", "16")
               .config("spark.driver.memory", "2g")
               .config("spark.ui.enabled", "false")
               .config("spark.driver.host", "127.0.0.1")
               .config("spark.driver.bindAddress", "127.0.0.1")
               .config("spark.sql.shuffle.partitions", "2")
               .config("spark.databricks.delta.snapshotPartitions", "2")
               .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
               .config("spark.sql.catalog.spark_catalog",
                       "org.apache.spark.sql.delta.catalog.DeltaCatalog"))
    jars = os.getenv("DELTA_JAR_DIR")
    if jars:
        paths = [Path(jars, f"{artifact}-4.0.0.jar").resolve()
                 for artifact in ("delta-spark_2.13", "delta-storage")]
        if os.name == "nt":
            builder = builder.config("spark.delta.logStore.file.impl", "io.delta.storage.LocalLogStore")
            builder = builder.config("spark.hadoop.fs.AbstractFileSystem.file.impl", "LocalContext")
            paths.append(Path(jars, "classes").resolve())
            paths.append(Path(jars, "localfs.jar").resolve())
            builder = builder.config("spark.hadoop.fs.file.impl",
                                     "com.globalmentor.apache.hadoop.fs.BareLocalFileSystem")
        builder = builder.config("spark.driver.extraClassPath", os.pathsep.join(map(str, paths)))
    else:
        from delta import configure_spark_with_delta_pip
        builder = configure_spark_with_delta_pip(builder)
    return builder.getOrCreate()

