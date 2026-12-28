/ Real-time database: today's ticks and fills in memory, from the tickerplant.
/   q rdb.q <tickerplant port> -p 127.0.0.1:5011

system "l ",(1_string first ` vs hsym .z.f),"/tca.q"

trade:([]sym:`symbol$();time:`timestamp$();price:`float$();size:`long$();
  exch:`symbol$();cond:`symbol$())
quote:([]sym:`symbol$();time:`timestamp$();bid:`float$();ask:`float$();
  bsize:`long$();asize:`long$())
fill:([]sym:`symbol$();time:`timestamp$();side:`symbol$();price:`float$();size:`long$())

.rdb.synthetic:0b
.rdb.asof:0Np    / replay time reached
.rdb.seen:0Np    / wall time of the last beat

upd:{[t;x] t insert cols[value t]#x;}
beat:{[time] .rdb.asof:time; .rdb.seen:.z.p;}
reset:{[synthetic]
  delete from `trade; delete from `quote; delete from `fill;
  .rdb.synthetic:synthetic; .rdb.asof:0Np;
  }

/ age is the wall time since the last beat, null if there has been none
.rdb.positions:{[]
  `asof`age`synthetic`positions!(.rdb.asof;.z.p-.rdb.seen;.rdb.synthetic;
    .tca.positions[fill;quote])
  }

/ the last n one-minute bars
.rdb.bars:{[s;n] b:.tca.bars[trade;s]; (neg n&count b)#b}

.rdb.tp:hopen `$"::",first .z.x
.rdb.tp (`sub;::)
