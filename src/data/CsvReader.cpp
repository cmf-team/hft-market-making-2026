#include "data/CsvReader.hpp"

#include <algorithm>
#include <fstream>
#include <sstream>
#include <stdexcept>

namespace cmf {

namespace {

std::vector<std::string> splitLine(const std::string& line, char delim = ',') {
    std::vector<std::string> tokens;
    std::stringstream ss(line);
    std::string tok;
    while (std::getline(ss, tok, delim))
        tokens.push_back(tok);
    return tokens;
}

} // namespace

std::vector<BookSnap> loadBookSnapshots(const std::string& path, CsvReaderConfig cfg) {
    std::ifstream file(path);
    if (!file.is_open()) throw std::runtime_error("Cannot open book CSV: " + path);

    std::string header_line;
    std::getline(file, header_line);
    auto headers = splitLine(header_line);

    int ts_col = -1;
    std::array<int, kBookDepth> bid_px{}, bid_sz{}, ask_px{}, ask_sz{};
    bid_px.fill(-1);
    bid_sz.fill(-1);
    ask_px.fill(-1);
    ask_sz.fill(-1);

    for (int i = 0; i < static_cast<int>(headers.size()); ++i) {
        const auto& h = headers[i];
        if (h == "timestamp") {
            ts_col = i;
            continue;
        }
        for (std::size_t d = 0; d < kBookDepth; ++d) {
            std::string di = std::to_string(d);
            if (h == "bids[" + di + "].price") bid_px[d] = i;
            else if (h == "bids[" + di + "].amount") bid_sz[d] = i;
            else if (h == "asks[" + di + "].price") ask_px[d] = i;
            else if (h == "asks[" + di + "].amount") ask_sz[d] = i;
        }
    }
    if (ts_col < 0) throw std::runtime_error("Missing 'timestamp' column in: " + path);

    std::vector<BookSnap> snaps;
    std::string line;
    while (std::getline(file, line)) {
        if (line.empty()) continue;
        auto cols = splitLine(line);
        if (static_cast<int>(cols.size()) <= ts_col) continue;

        NanoTime ts = std::stoll(cols[ts_col]);
        if (ts < cfg.start_ts || ts > cfg.end_ts) continue;

        BookSnap snap;
        snap.timestamp = ts;
        std::size_t d_max = std::min(cfg.depth, kBookDepth);
        for (std::size_t d = 0; d < d_max; ++d) {
            auto get = [&](int col) -> double {
                return (col >= 0 && col < static_cast<int>(cols.size())) ? std::stod(cols[col]) : 0.0;
            };
            snap.bids[d] = {get(bid_px[d]), get(bid_sz[d])};
            snap.asks[d] = {get(ask_px[d]), get(ask_sz[d])};
        }
        snaps.push_back(snap);
    }
    return snaps;
}

std::vector<Trade> loadTrades(const std::string& path, CsvReaderConfig cfg) {
    std::ifstream file(path);
    if (!file.is_open()) throw std::runtime_error("Cannot open trades CSV: " + path);

    std::string header_line;
    std::getline(file, header_line);
    auto headers = splitLine(header_line);

    int ts_col = -1, side_col = -1, price_col = -1, size_col = -1;
    for (int i = 0; i < static_cast<int>(headers.size()); ++i) {
        if (headers[i] == "timestamp") ts_col = i;
        else if (headers[i] == "side") side_col = i;
        else if (headers[i] == "price") price_col = i;
        else if (headers[i] == "amount" || headers[i] == "size") size_col = i;
    }
    if (ts_col < 0 || price_col < 0 || size_col < 0)
        throw std::runtime_error("Missing required columns in trade CSV: " + path);

    std::vector<Trade> trades;
    std::string line;
    while (std::getline(file, line)) {
        if (line.empty()) continue;
        auto cols = splitLine(line);

        NanoTime ts = std::stoll(cols[ts_col]);
        if (ts < cfg.start_ts || ts > cfg.end_ts) continue;

        Side side = Side::None;
        if (side_col >= 0 && side_col < static_cast<int>(cols.size()))
            side = (cols[side_col] == "buy") ? Side::Buy : Side::Sell;

        trades.push_back({ts, side, std::stod(cols[price_col]), std::stod(cols[size_col])});
    }
    return trades;
}

std::vector<MarketEvent> loadEvents(const std::string& book_csv, const std::string& trades_csv,
                                    CsvReaderConfig cfg) {
    auto books = loadBookSnapshots(book_csv, cfg);
    auto trades = loadTrades(trades_csv, cfg);

    std::vector<MarketEvent> events;
    events.reserve(books.size() + trades.size());
    for (auto& b : books) events.emplace_back(b);
    for (auto& t : trades) events.emplace_back(t);

    std::stable_sort(events.begin(), events.end(), [](const MarketEvent& a, const MarketEvent& b) {
        auto ts = [](const MarketEvent& e) { return std::visit([](const auto& x) { return x.timestamp; }, e); };
        return ts(a) < ts(b);
    });
    return events;
}

} // namespace cmf
