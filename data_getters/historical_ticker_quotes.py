# Databricks notebook source
from pyspark.sql.types import StructType, StructField, StringType, IntegerType, DoubleType
import pyspark.sql.functions as F

# COMMAND ----------

path = '/mnt/stock_analysis/historical_ticker_quotes/daily/us/'
dbutils.fs.ls(path)

# COMMAND ----------

schema = StructType(
    [
        StructField("TICKER", StringType(), True),
        StructField("PER", StringType(), True),
        StructField("DATE", IntegerType(), True),
        StructField("TIME", IntegerType(), True),
        StructField("OPEN", DoubleType(), True),
        StructField("HIGH", DoubleType(), True),
        StructField("LOW", DoubleType(), True),
        StructField("CLOSE", DoubleType(), True),
        StructField("VOL", DoubleType(), True),
        StructField("OPENINT", IntegerType(), True),
    ]
)

# COMMAND ----------

historical_ticker_quotes = (spark.read
                            .option("recursiveFileLookup", "true")
                            .option("header", True)
                            .option("inferSchema", True)
                            .schema(schema)
                            .load(path,format="csv", pathGlobFilter="*.txt")
                            ).withColumn("exchange", F.input_file_name())
display(historical_ticker_quotes)

# COMMAND ----------

df = (historical_ticker_quotes.withColumn("exchange", F.split(str="exchange", pattern="/")[6])
      .withColumn("DATE", F.to_date("DATE", "yyyyMMdd"))
      )
df = df.withColumn("exchange", F.regexp_replace(string="exchange",pattern="%20",replacement="_"))
display(df)

# COMMAND ----------

df.write.mode("overwrite").saveAsTable('stock_analysis.historical_ticker_quotes')
