//; name_a = parameter('NAMEA', 'raw_leaf.v')
//; mode_a = parameter('MODEA', 'plain')
//; name_b = parameter('NAMEB', 'raw_leaf.v')
//; mode_b = parameter('MODEB', 'plain')
//; a = generate('cpy', 'u_a', N=1, NAME=name_a, MODE=mode_a)
//; b = generate('cpy', 'u_b', N=2, NAME=name_b, MODE=mode_b)
module `mname` ();
    `a.instantiate()`
    `b.instantiate()`
endmodule
