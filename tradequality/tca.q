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
