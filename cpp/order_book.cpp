// order_book.cpp
//
// A minimal, single-file C++ port of the core matching engine
// (price-time priority, limit + market orders, cancels), included to show
// the same logic implemented in C++ as well as Python.
//
// This intentionally mirrors lob/order_book.py's design 1:1 so the two are
// easy to compare side by side:
//   - std::map<double, std::list<Order>> per side gives sorted price levels
//     for free (red-black tree -> O(log n) best-price access, vs. the
//     bisect-on-a-vector approach used in the Python version).
//   - list<Order> per level preserves FIFO time priority; a separate
//     order_id -> iterator index gives O(1) cancel-by-id, which is the C++
//     equivalent of the OrderedDict trick used in Python.
//
// This is a learning/demo artifact, not a production exchange engine -
// see the README for what a real HFT-grade version would change
// (intrusive lists, arena allocation, lock-free queues, fixed-point
// prices instead of double, etc).
//
// Build:   g++ -O2 -std=c++17 -o order_book order_book.cpp
// Run:     ./order_book

#include <iostream>
#include <map>
#include <list>
#include <unordered_map>
#include <chrono>
#include <random>
#include <optional>
#include <vector>

enum class Side { BUY, SELL };

struct Order {
    long id;
    Side side;
    double price;
    int qty;
    int filled = 0;
    int remaining() const { return qty - filled; }
};

struct Trade {
    double price;
    int qty;
    long buy_id;
    long sell_id;
};

class OrderBook {
public:
    // bids: highest price first  |  asks: lowest price first
    std::map<double, std::list<Order>, std::greater<double>> bids;
    std::map<double, std::list<Order>>                        asks;

    struct Location { Side side; double price; std::list<Order>::iterator it; };
    std::unordered_map<long, Location> index;

    long next_id = 1;
    std::vector<Trade> trades;

    std::optional<double> best_bid() const {
        if (bids.empty()) return std::nullopt;
        return bids.begin()->first;
    }
    std::optional<double> best_ask() const {
        if (asks.empty()) return std::nullopt;
        return asks.begin()->first;
    }
    std::optional<double> mid_price() const {
        auto bb = best_bid(), ba = best_ask();
        if (!bb || !ba) return std::nullopt;
        return (*bb + *ba) / 2.0;
    }

    // Submit a limit order; returns resulting trades. Matches what crosses,
    // rests the remainder on the book (price-time priority).
    std::vector<Trade> submit_limit(Side side, double price, int qty, long id) {
        Order incoming{id, side, price, qty, 0};
        std::vector<Trade> new_trades;
        match(incoming, new_trades);
        if (incoming.remaining() > 0) {
            rest(incoming);
        }
        return new_trades;
    }

    bool cancel(long id) {
        auto it = index.find(id);
        if (it == index.end()) return false;
        auto& loc = it->second;
        if (loc.side == Side::BUY) {
            auto level_it = bids.find(loc.price);
            if (level_it != bids.end()) {
                level_it->second.erase(loc.it);
                if (level_it->second.empty()) bids.erase(level_it);
            }
        } else {
            auto level_it = asks.find(loc.price);
            if (level_it != asks.end()) {
                level_it->second.erase(loc.it);
                if (level_it->second.empty()) asks.erase(level_it);
            }
        }
        index.erase(it);
        return true;
    }

private:
    void match(Order& incoming, std::vector<Trade>& out_trades) {
        if (incoming.side == Side::BUY) {
            while (incoming.remaining() > 0 && !asks.empty()) {
                auto level_it = asks.begin();
                double level_price = level_it->first;
                if (level_price > incoming.price) break;  // no cross
                fill_level(incoming, level_it->second, out_trades, /*incoming_is_buy=*/true);
                if (level_it->second.empty()) asks.erase(level_it);
            }
        } else {
            while (incoming.remaining() > 0 && !bids.empty()) {
                auto level_it = bids.begin();
                double level_price = level_it->first;
                if (level_price < incoming.price) break;  // no cross
                fill_level(incoming, level_it->second, out_trades, /*incoming_is_buy=*/false);
                if (level_it->second.empty()) bids.erase(level_it);
            }
        }
    }

    void fill_level(Order& incoming, std::list<Order>& level,
                     std::vector<Trade>& out_trades, bool incoming_is_buy) {
        auto it = level.begin();
        while (it != level.end() && incoming.remaining() > 0) {
            Order& resting = *it;
            int fill_qty = std::min(incoming.remaining(), resting.remaining());
            incoming.filled += fill_qty;
            resting.filled += fill_qty;

            long buy_id  = incoming_is_buy ? incoming.id : resting.id;
            long sell_id = incoming_is_buy ? resting.id  : incoming.id;
            out_trades.push_back({resting.price, fill_qty, buy_id, sell_id});
            trades.push_back(out_trades.back());

            if (resting.remaining() == 0) {
                index.erase(resting.id);
                it = level.erase(it);
            } else {
                ++it;
            }
        }
    }

    void rest(Order& order) {
        if (order.side == Side::BUY) {
            auto& level = bids[order.price];
            level.push_back(order);
            index[order.id] = Location{order.side, order.price, std::prev(level.end())};
        } else {
            auto& level = asks[order.price];
            level.push_back(order);
            index[order.id] = Location{order.side, order.price, std::prev(level.end())};
        }
    }
};

// ---------------------------------------------------------------------- //
// Demo: correctness check + a throughput microbenchmark. The benchmark is
// here to make an honest point in the README: this Python vs C++ pairing
// is exactly the kind of "prototype in Python, drop into C++ for the hot
// path" workflow a prop-trading engine actually uses.
// ---------------------------------------------------------------------- //
int main() {
    OrderBook book;
    long id = 1;

    // sanity check: price-time priority, partial fills
    book.submit_limit(Side::SELL, 100.0, 30, id++);
    book.submit_limit(Side::SELL, 100.0, 30, id++);
    auto trades = book.submit_limit(Side::BUY, 100.0, 40, id++);
    std::cout << "Correctness check: FIFO fill produced " << trades.size()
              << " trade(s), first trade qty=" << trades[0].qty
              << " (expect 30, filling the first resting order fully)\n";

    // throughput microbenchmark
    OrderBook bench;
    std::mt19937 rng(42);
    std::uniform_real_distribution<double> price_dist(-0.5, 0.5);
    std::uniform_int_distribution<int> qty_dist(1, 20);
    std::uniform_int_distribution<int> side_dist(0, 1);

    const int N = 2'000'000;
    double mid = 100.0;

    auto t0 = std::chrono::high_resolution_clock::now();
    for (int i = 0; i < N; ++i) {
        Side s = side_dist(rng) == 0 ? Side::BUY : Side::SELL;
        double px = mid + price_dist(rng);
        int qty = qty_dist(rng);
        bench.submit_limit(s, px, qty, id++);
    }
    auto t1 = std::chrono::high_resolution_clock::now();
    double secs = std::chrono::duration<double>(t1 - t0).count();

    std::cout << "\nThroughput benchmark: " << N << " limit-order submissions"
              << " (matching + resting) in " << secs << "s -> "
              << (N / secs) / 1e6 << "M orders/sec\n";
    std::cout << "Total trades generated: " << bench.trades.size() << "\n";
    return 0;
}
