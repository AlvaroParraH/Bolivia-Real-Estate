{{
    config(
        materialized='table',
        tags=['staging', 'alfa']
    )
}}

with staged as (
    select
        try_to_timestamp_tz(nullif(t.$1::string, '')) as insert_datetime,
        nullif(t.$2::string, '') as city,
        nullif(t.$3::string, '') as property_id,
        nullif(t.$4::string, '') as property_type,
        nullif(t.$5::string, '') as transaction_type,
        nullif(t.$6::string, '') as title,
        nullif(t.$7::string, '') as location,
        try_to_number(nullif(t.$8::string, ''), 18, 2) as area_m2,
        try_to_number(nullif(t.$9::string, '')) as bedrooms,
        try_to_number(nullif(t.$10::string, '')) as bathrooms,
        nullif(t.$11::string, '') as price_text,
        try_to_number(nullif(t.$12::string, ''), 18, 2) as price_amount,
        nullif(t.$13::string, '') as currency,
        nullif(t.$14::string, '') as url,
        nullif(t.$15::string, '') as thumbnail_url,
        metadata$filename::string as source_file,
        regexp_substr(metadata$filename::string, '(\\d{8}_\\d{6})', 1, 1, 'e', 1) as batch_timestamp,
        current_timestamp() as loaded_at
    from {{ scraper_stage_path('alfa') }}
    (
        file_format => '{{ scraper_file_format() }}',
        pattern => '.*\\.csv'
    ) t
)

select *
from staged
