import duckdb

def create_database(db_name="market.duckdb"):
    con = duckdb.connect(db_name)

    con.execute(
        '''
        CREATE TABLE IF NOT EXISTS candles (
            symbol VARCHAR,
            date DATE,
            open DOUBLE,
            high DOUBLE,
            low DOUBLE,
            close DOUBLE,
            volume BIGINT,
            deliverable BIGINT,
            percent_deliverable DOUBLE
        )
        '''
    )

    return con
