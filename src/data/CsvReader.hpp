#pragma once

#include "common/MarketData.hpp"

#include <limits>
#include <string>
#include <vector>

namespace cmf {

struct CsvReaderConfig {
    std::size_t depth = kBookDepth;
    NanoTime start_ts = 0;
    NanoTime end_ts = std::numeric_limits<NanoTime>::max();
};

// Parses book CSV with headers: timestamp, bids[i].price, bids[i].amount, asks[i].price, asks[i].amount
std::vector<BookSnap> loadBookSnapshots(const std::string& path, CsvReaderConfig cfg = {});

// Parses trade CSV with headers: timestamp, side ("buy"/"sell"), price, amount
std::vector<Trade> loadTrades(const std::string& path, CsvReaderConfig cfg = {});

// Loads both files and merges events sorted by timestamp
std::vector<MarketEvent> loadEvents(const std::string& book_csv, const std::string& trades_csv,
                                    CsvReaderConfig cfg = {});

} // namespace cmf
