# Databricks notebook source
from pyspark.sql.window import Window
# from datetime import days
import pyspark.sql.functions as F
w = (Window.orderBy(F.col("timestamp")).rangeBetween(start=, 0))


# COMMAND ----------

df = sqlContext.table('hive_metastore.stock_analysis.historical_ticker_quotes').where("TICKER = 'NVDA.US'").limit(100)

# COMMAND ----------

df = df.withColumn('timestamp', df.DATE.cast('timestamp'))

# COMMAND ----------

display(df)

# COMMAND ----------

windowSpec = Window.orderBy("timestamp").rangeBetween(-1, 0)

# COMMAND ----------

windowSpec = Window.orderBy("timestamp").rangeBetween("-7 days", "0")
# Defines a Window Specification with a ROW frame.
windowSpec.rowsBetween(start, end)
# Defines a Window Specification with a RANGE frame.
windowSpec.rangeBetween(start, end)

# COMMAND ----------

## window spec

window = Window.partitionBy(F.window("timestamp", "7 days"))

# COMMAND ----------


df = df.withColumn('rolling_average', f.avg("dollars").over(Window.partitionBy(f.window("timestampGMT", "7 days"))))

# COMMAND ----------

df = df.withColumn('rolling_average', F.avg("close").over(windowSpec))
display(df)

# COMMAND ----------


