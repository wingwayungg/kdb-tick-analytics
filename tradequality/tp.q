/ Tickerplant: writes every tick to a log, then sends it to the subscribers.
/   q tp.q <log dir> -p 127.0.0.1:5010
/ The log holds the ticks since the last reset, as (`upd;table;rows) messages.

.tp.log:` sv (hsym `$first .z.x),`tp.log
.tp.subs:`int$()
.tp.open:{.tp.log set (); .tp.h:hopen .tp.log}
.tp.pub:{[msg] (neg .tp.subs)@\:msg;}

sub:{[] .tp.subs:distinct .tp.subs,.z.w;}
upd:{[t;x] .tp.h enlist m:(`upd;t;x); .tp.pub m}
/ the replay clock; not logged
beat:{[time] .tp.pub (`beat;time)}
/ start of a new replay loop: an empty log, and subscribers empty their tables
reset:{[synthetic] hclose .tp.h; .tp.open[]; .tp.pub (`reset;synthetic)}

.z.pc:{.tp.subs:.tp.subs except x}
.tp.open[]
