// main function for the hft-market-making app
// please, keep it minimalistic

#include "common/BasicTypes.hpp"
#include "common/MarketData.hpp"
#include "data/CsvReader.hpp"
#include "engine/Engine.hpp"
#include "strategy/AvellanedaStoikov2008.hpp"
#include "strategy/AvellanedaStoikovMicro.hpp"

#include <iostream>
#include <vector>

using namespace cmf;

static void printResult(const char* name, const BacktestResult& r) {
    std::cout << name << ":"
              << "  events=" << r.total_events << "  orders=" << r.total_orders
              << "  fills=" << r.total_fills << "  inventory=" << r.inventory
              << "  mtm_pnl=" << r.mtm_pnl << "\n";
}

int main(int argc, const char* argv[]) {
    try {
        std::vector<MarketEvent> events;

        if (argc >= 3) {
            std::cout << "Loading data: book=" << argv[1] << " trades=" << argv[2] << "\n";
            events = loadEvents(argv[1], argv[2]);
            std::cout << "Loaded " << events.size() << " events\n";
        } else {
            // Synthetic 5-event demo
            BookSnap book;
            book.timestamp = 1'000'000;
            book.bids[0] = {99.50, 500.0};
            book.bids[1] = {99.00, 1000.0};
            book.bids[2] = {98.50, 2000.0};
            book.asks[0] = {100.50, 500.0};
            book.asks[1] = {101.00, 1000.0};
            book.asks[2] = {101.50, 2000.0};

            Trade buy_trade{2'000'000, Side::Buy, 100.50, 600.0};
            Trade sell_trade{3'000'000, Side::Sell, 99.50, 400.0};

            events = {book, buy_trade, sell_trade};
        }

        EngineConfig cfg;
        cfg.placement_latency_ns = 0; // zero latency for the demo

        AvellanedaStoikov2008 as2008;
        printResult("AS-2008 ", Engine(cfg).run(as2008, events));

        AvellanedaStoikovMicro asMicro;
        printResult("AS-Micro", Engine(cfg).run(asMicro, events));

        return 0;
    } catch (const std::exception& ex) {
        std::cerr << "Fatal: " << ex.what() << "\n";
        return 1;
    }
}
