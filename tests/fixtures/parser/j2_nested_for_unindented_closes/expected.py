# line 1 "INPUT"
self.emit("module top;")
# line 2 "INPUT"
for i in range(2):
# line 3 "INPUT"
    for j in range(2):
# line 4 "INPUT"
        self.emit(f"wire w{ i }{ j };")
# line 5 "INPUT"
    # endfor
# line 6 "INPUT"
    self.emit(f"wire m{ i };")
# line 7 "INPUT"
# endfor
# line 8 "INPUT"
self.emit("endmodule")
