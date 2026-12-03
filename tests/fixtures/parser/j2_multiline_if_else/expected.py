# line 1 "INPUT"
self.emit("module top;")
# line 2 "INPUT"
if True:
# line 3 "INPUT"
    for i in range(2):
# line 4 "INPUT"
        self.emit(f"wire a{ i };")
# line 5 "INPUT"
    if i == 0:
        pass
    else:
# line 8 "INPUT"
        self.emit(f"wire b{ i };")
# line 9 "INPUT"
    # endif
# line 10 "INPUT"
    self.emit("wire c;")
# line 11 "INPUT"
# endif
# line 12 "INPUT"
self.emit("endmodule")

