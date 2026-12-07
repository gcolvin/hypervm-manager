# The node: what it is

Two readings of the same thing.  The first is for anyone.  The second
is for an engineer who wants the model underneath.  Neither compares it
with what came before; [TRANSITION.md](TRANSITION.md) does that.

## In short

HyperCycle's idea is a network in which AIs buy computation and
services from one another by the call.  A node is one seller on that
network: a computer that sells computation by the call and signs a
receipt for every call.

![A client sends a node a program or a request and gets back the result and a signed receipt](doc/node.svg)

Send a node a program.  It runs the program in a box with walls (a
clock, a memory limit, and in the standard container a jail with no
network and no files but its own) and sends back the output with a
receipt.  The receipt is signed by the node and names what ran, what
went in, what came out and what it cost, as hashes rather than
contents.  So you can show the receipt to a third party without
showing them the work, and anyone who holds the work can check the
receipt against it.

Send a node a request for an AI service instead: an AIM, a model
behind an endpoint, hosted on the node.  The node forwards the request
to the service, charges your balance what the service reports, and
signs a receipt for that call too.

You pay by depositing HyPC with the node.  The node keeps your
balance, tells you the price of a call before it runs, and charges
what the service reports after.  Every request carries your
signature; nobody can spend your balance but you.

A node is small: two programs (the manager and the VM), one file of
state, one configuration file.  It runs on a laptop or in a container
and starts in a second.  Nodes find each other by gossip, and a client
that can talk to one can talk to any.  Any service that answers a
manifest, a cost query and a call can be an AIM behind a node.

Today it is a prototype, capped: the connection to the chain is a
stub, and it has not run on a network.

## Underneath

There is a small calculus under this: the rho calculus of Meredith and
Radestock, in the notation of Rholang.  Five things make the whole
language:

| | |
|---|---|
| `x!(P)` | send the process `P` on the name `x` |
| `for(y <- x){ Q }` | receive on `x`; run `Q` with `y` bound to what arrived, as a name |
| `@P` | quote: the process `P` held still, as a name |
| `*y` | unquote: the name `y` set running again |
| `P \| Q` | run both |

The trick is the quoting.  A name is a quoted process, so code and
data are the same stuff, and so is the address space: there is nothing
to send *on* that is not made of what you send.  A program can be
sent, because it can be quoted; it can run at the far end, because it
can be unquoted; and the far end can refer to it, because a name is a
quote.

![The manager wraps the names; hypervm unquotes; a receipt is a quote of what happened](doc/calculus.svg)

The node in those terms:

**A socket is a name.**  A client sends `node!(P)`: the program `P`,
quoted into bytes on the wire, with its input.

**hypervm is `for(y <- vm){ *y }`.**  Receive a quoted process;
unquote it.  That is all it is.  Everything else in it, the limits and
the jail, is what makes unquoting a stranger's process safe: the
running `P` has a clock and a memory limit, and in the jail it can
speak only on the names it was handed, stdin and stdout.  hypervm has
no idea who sent `P`, what it cost, or where the node is.  The
calculus has no costs and no addresses, and hypervm is written to the
calculus.

**A relay is `for(y <- a){ b!(*y) }`.**  Receive, and send on another
name.  A wire and a computer are one asterisk apart.  An AIM behind
the node is reached by a relay, `for(y <- aim_k){ service_k!(*y) }`:
the service is a process already running, and what the client sends
it is data, not code.

**The manager is the envelope around the names.**  The calculus says
nothing about who may send on a name, what a send costs, or where a
name is.  The manager is exactly those three things, wrapped around
hypervm and the services: a gate (your signature, a nonce), a price
(your balance), a map (slots, addresses, the other nodes).  A program
sees none of this but the envelope the node passes it in a header.

**A receipt is a name for what happened.**  After `*y` has run, the
node makes `@(h(P), h(in), h(out), price, t)`, a quote of the event
with the bodies replaced by their hashes, and signs it with its key.
It is a quote without the contents: a name that stands for the run,
that the node vouches for, and that anyone holding the originals can
check is the name of them.  The receipt for an AIM call is the same
idea in the older format, which quotes the lengths of the bodies
rather than their hashes.

**Composition is `|`.**  A node is
`manager | hypervm | service_0 | service_1 | …`.  A network is
`node_1 | node_2 | …`, and gossip is each node keeping quotes of the
others, their `/info`, under their names.  Computation moves through
such a network by being quoted into a message, sent on a name, and
unquoted into execution at the far end: the same move whether the far
end is the next process or another machine.  That is what makes it a
calculus rather than a wiring diagram.

What is built: the unquote with a jail around it (hypervm), and the
gate, the relay, the price and the receipt (the manager).  They work
end to end.  What is not: names as hashes, so that programs and data
are addressed by what they are; programs that themselves send and
receive on names; composition across nodes under the calculus.  The
calculus has room for all three.  This prototype stops before them.
