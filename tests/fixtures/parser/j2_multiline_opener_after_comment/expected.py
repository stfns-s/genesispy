# line 1 "INPUT"
self.emit("module top;")
# line 2 "INPUT"
for i in range(2):
# line 3 "INPUT"
    # widths of the inner nets
    for j in range(2):
# line 5 "INPUT"
        self.emit(f"wire w{ i }{ j };")
# line 6 "INPUT"
    # endfor
# line 7 "INPUT"
    self.emit(f"wire m{ i };")
# line 8 "INPUT"
# endfor
# line 9 "INPUT"
self.emit("endmodule")
