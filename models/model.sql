-- Databricks notebook source
select 
  submissions.cik,
  submissions.filed,
  submissions.fy as fiscal_year,
  submissions.fye as fiscal_year_end,
  submissions.fp as fiscal_period,
  submissions.period as balance_sheet_date,
  to_date(ddate, 'yyyyMMdd') period_end_date,
  quarter(
    add_months(to_date(ddate, 'yyyyMMdd'), -1)
    ) qtr,
  numbers.* 
from dera.numbers
left join dera.submissions on numbers.adsh = submissions.adsh
where tag = 'Revenues' 
and qtrs = 1
and fy in (2014, 2015)
and cik = '1045810' -- 1045810 = Nvidia
-- and submissions.adsh = '0001045810-23-000093'
and form in ('10-Q', '10-K')
-- order by year(to_date(ddate, 'yyyyMMdd')),quarter(to_date(ddate, 'yyyyMMdd')),filed
order by submissions.period


-- COMMAND ----------

select distinct submissions.fye, to_date(fye, 'Mdd'), month(to_date(fye, 'Mdd')) from dera.submissions

-- COMMAND ----------

select * from dera.submissions 
where fy in (2014, 2015)
and cik = '1045810'
order by fy

-- COMMAND ----------

select *   from dera.numbers
  where adsh in ('0001045810-16-000205') and tag = 'Revenues' 

-- COMMAND ----------

  select * from dera.submissions
  where adsh in ('0001045810-23-000093')


-- COMMAND ----------

create or replace view stock_analysis.year_end_reports as 
with fy_reports as (
  select
    adsh,
    submissions.cik,
    submissions.name,
    form,
    fy as fiscal_year,
    fp as fiscal_period,
    to_date(period, 'yyyyMMdd') as period,
    year(to_date(period, 'yyyyMMdd')) as fiscal_year2,
    filed,
    `exchange`,
    ticker
  from
    dera.submissions -- select * from dera.submissions
    left join stock_analysis.company_ticker_and_exchange on submissions.cik = company_ticker_and_exchange.cik
  where
    form = '10-K'
    and ticker is not null
    and fp = "FY"
),
revenue as (
  select adsh, value as revenue, year(to_date(ddate, 'yyyyMMdd')) as fiscal_year
  from dera.numbers
  where tag == "Revenues" and qtrs = 4
)

select
  fy_reports.*,
  revenue.revenue,
  revenue.fiscal_year as fy
from
  fy_reports
left join revenue on fy_reports.adsh = revenue.adsh and fy_reports.fiscal_year = revenue.fiscal_year

-- COMMAND ----------

select * from stock_analysis.year_end_reports
where cik == "1045810"

-- COMMAND ----------

select * from stock_analysis.company_ticker_and_exchange
where cik = 1045810
limit 100

-- COMMAND ----------


#create window by casting timestamp to long (number of seconds)
w = (Window.orderBy(F.col("timestampGMT").cast('long')).rangeBetween(-days(7), 0))

df = df.withColumn('rolling_average', F.avg("dollars").over(w))

-- COMMAND ----------

select *, cast(cast(DATE as timestamp) as Long) as foo
from stock_analysis.historical_ticker_quotes
where TICKER like '%NVDA%'
limit 10
