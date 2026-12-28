/ Trade cost analysis: VWAP and slippage.
/ Times are UTC timestamps. IBKR ticks are only stamped to the second.

/ Sale-condition codes left out of the benchmark because the price was not set
/ by the market at that moment: 4 derivatively priced, 7 qualified contingent,
/ V contingent, W/B average price, C/N/R non-standard settlement, H price
/ variation, P prior reference price, M/Q official close/open.
.tca.excl:"47VWBCNRHPMQ"

/ empty quote table, used when no quotes have been saved
.tca.noquotes:([]sym:`symbol$();time:`timestamp$();bid:`float$();ask:`float$())

/ distinct condition values in x that contain no excluded code
.tca.good:{[x]
  u:distinct x;
  u where not "b"$any each (string u) in\: .tca.excl
  }

/ the trades left after removing the excluded conditions
.tca.clean:{[t]
  g:.tca.good t`cond;
  select from t where cond in g
  }

/ one symbol-day from the HDB, with enumerated columns turned into plain symbols
.tca.trades:{[d;s]
  update sym:value sym,exch:value exch,cond:value cond from select from trade where date=d,sym=s
  }

.tca.quotes:{[d;s]
  $[`quote in tables[];
    update sym:value sym from select from quote where date=d,sym=s;
    .tca.noquotes]
  }

/ VWAP of symbol s between two times, both inclusive
.tca.vwap:{[t;s;st;et]
  exec size wavg price from t where sym=s,time within (st;et)
  }

/ whole-table VWAP before and after removing the excluded conditions
.tca.compare:{[t]
  g:.tca.good t`cond;
  c:select from t where cond in g;
  `raw`clean`volume`cleanvolume!(
    exec size wavg price from t;
    exec size wavg price from c;
    exec sum size from t;
    exec sum size from c)
  }

/ Score each order. Positive slippage is always a cost.
/   o: orderid sym side(buy|sell) qty arrival    f: orderid time price size
/   t: sym time price size cond                  qt: sym time bid ask
/ Arrival price: last mid from a second before the arrival second, so a quote
/ stamped in the same second is never used early. Falls back to the last trade.
/ VWAP runs from arrival to last fill, only for orders with more than one fill.
.tca.score:{[o;f;t;qt]
  if[not all o[`side] in `buy`sell;'"side must be buy or sell"];
  t:`sym`time xasc .tca.clean t;
  m:`sym`time xasc select sym,time,mid:0.5*bid+ask from qt where bid>0,ask>=bid;
  p:select sym,time,lasttrd:price from t;
  a:select avgpx:size wavg price,filled:sum size,nfills:count i,lastfill:max time by orderid from f;
  r:update start:0D00:00:01 xbar arrival from o lj a;
  r:update time:start-1 from r;
  r:aj[`sym`time;r;m];
  r:aj[`sym`time;r;p];
  v:{[t;n;s;st;et] $[n>1;.tca.vwap[t;s;st;et];0n]}[t]'[r`nfills;r`sym;r`start;r`lastfill];
  r:update vwap:"f"$v,arrpx:lasttrd^mid,sgn:?[side=`buy;1;-1] from r;
  r:update arrsrc:?[not null mid;`mid;?[not null lasttrd;`last_trade;`none]] from r;
  select orderid,sym,side,qty,filled,nfills,arrival,lastfill,avgpx,arrpx,arrsrc,vwap,
    slipbps:1e4*sgn*(avgpx-arrpx)%arrpx,
    vwapbps:1e4*sgn*(avgpx-vwap)%vwap,
    cost:sgn*filled*avgpx-arrpx
    from r
  }

/ One row per strategy over many scored orders, weighted by value, so a large
/ order counts for more than a small one.
/   r: strategy filled arrpx cost vwap vwapbps
/ slipbps is total cost over total value at arrival. vwapbps weights each order
/ by its filled value at VWAP. An order with no value for a measure is left out
/ of that measure: m marks the orders with a cost, v those with a VWAP.
.tca.summary:{[r]
  r:update m:not null cost,v:not null vwapbps from r;
  a:select orders:sum m,filled:sum filled*m,cost:sum cost*m,notional:sum filled*arrpx*m,
    vwaporders:sum v,vvalue:sum filled*vwap*v,weighted:sum vwapbps*filled*vwap*v
    by strategy from r;
  select strategy,orders,filled,cost:?[orders>0;cost;0n],slipbps:1e4*cost%notional,
    vwaporders,vwapbps:weighted%vvalue from 0!a
  }

/ a simulated slice is not filled if the last quote is older than this, so an
/ order outside the saved windows cannot fill at a quote from hours earlier
.tca.maxage:0D00:01

/ SIMULATED fills: each order's qty in n equal slices, `every apart, the first
/ at arrival. Buys fill at the ask and sells at the bid, using the last quote
/ stamped before the slice's second. Market impact is ignored.
/   o: orderid sym side(buy|sell) qty arrival    qt: sym time bid ask
.tca.sim:{[o;qt;n;every]
  if[not all o[`side] in `buy`sell;'"side must be buy or sell"];
  s:ungroup update k:count[o]#enlist til n from o;
  / any remainder goes one share each to the first slices
  s:update size:(qty div n)+k<qty mod n,filltime:arrival+k*every from s;
  s:update time:(0D00:00:01 xbar filltime)-1 from s;
  q:`sym`time xasc select sym,time,qtime:time,bid,ask from qt where bid>0,ask>=bid;
  r:aj[`sym`time;s;q];
  select orderid,time:filltime,price:?[side=`buy;ask;bid],size from r
    where size>0,not null qtime,.tca.maxage>=(0D00:00:01 xbar filltime)-qtime
  }

/ Data checks on one symbol-day of trades or quotes. Nothing is removed.
/ A gap is more than .tca.maxage between one tick and the next. A duplicate is a
/ row identical to an earlier one, which can be two real trades in one second.
/ Quotes also get: crossed (bid over ask), locked (bid equals ask), and rows
/ with no usable price.
.tca.check:{[t]
  s:asc t`time;
  g:(1_s)-(-1_s);
  r:`rows`start`end`gaps`maxgap`dups!(count t;first s;last s;sum g>.tca.maxage;
    $[count g;max g;0Nn];(count t)-count distinct t);
  if[`bid in cols t;
    ok:(t[`bid]>0)&t[`ask]>0;
    r,:`crossed`locked`badprice!(sum ok&t[`bid]>t`ask;sum ok&t[`bid]=t`ask;sum not ok)];
  enlist r
  }

/ the two ticks either side of each gap
.tca.gaplist:{[t]
  s:asc t`time;
  i:where .tca.maxage<(1_s)-(-1_s);
  ([]start:s i;end:s 1+i)
  }

/ Open positions from fills, marked at each symbol's latest mid quote. Buys only.
/   f: sym price size    qt: sym time bid ask
.tca.positions:{[f;qt]
  p:select qty:sum size,avgcost:size wavg price by sym from f;
  m:select price:last 0.5*bid+ask by sym from `time xasc select from qt where bid>0,ask>=bid;
  r:update mktval:qty*price from (0!p) lj m;
  update pnl:mktval-qty*avgcost,pnlpct:100*(price-avgcost)%avgcost from r
  }

/ one-minute bars of symbol s, without the excluded conditions
.tca.bars:{[t;s]
  c:`time xasc .tca.clean select from t where sym=s;
  0!select open:first price,high:max price,low:min price,close:last price,volume:sum size
    by time:0D00:01 xbar time from c
  }

/ every date and symbol that has trades or quotes
.tca.symdays:{[]
  k:key select n:count i by date,sym from trade;
  if[`quote in tables[]; k,:key select n:count i by date,sym from quote];
  `date`sym xasc distinct update sym:value sym from k
  }
