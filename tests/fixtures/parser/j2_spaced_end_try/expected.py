# line 1 "INPUT"
self.emit("module top;")
# line 2 "INPUT"
for i in range(2):
# line 3 "INPUT"
    try:
# line 4 "INPUT"
        self.emit(f"wire t{ i };")
# line 5 "INPUT"
    except ValueError:
# line 6 "INPUT"
        pass
# line 7 "INPUT"
    # end try
# line 8 "INPUT"
# endfor
# line 9 "INPUT"
self.emit("wire after;")
# line 10 "INPUT"
self.emit("endmodule")
