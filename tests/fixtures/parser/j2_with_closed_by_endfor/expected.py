# line 1 "INPUT"
self.emit("module top;")
# line 2 "INPUT"
for i in range(2):
# line 3 "INPUT"
    with open(__file__) as fh:
# line 4 "INPUT"
        self.emit(f"wire w{ i };")
# line 5 "INPUT"
# endfor
# line 6 "INPUT"
self.emit("wire after;")
# line 7 "INPUT"
self.emit("endmodule")
