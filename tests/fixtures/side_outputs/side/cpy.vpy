//; name = parameter('NAME', 'raw_leaf.v')
//; mode = parameter('MODE', 'plain')
//; n = parameter('N', 1)
//; edits = {
//;     'plain': None,
//;     'unlisted': None,
//;     'edit': lambda t: t.replace('raw_leaf', 'raw_leaf2'),
//;     'none': lambda t: None,
//; }
//; self.copy_side_file(name, listed=mode != 'unlisted', edit=edits[mode])
module `mname` ();
endmodule
