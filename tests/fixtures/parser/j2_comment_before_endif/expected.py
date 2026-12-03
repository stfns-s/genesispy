# line 1 "INPUT"
self.emit("module top;")
# line 2 "INPUT"
for i in range(2):
# line 3 "INPUT"
    if i == 0:
# line 4 "INPUT"
        self.emit("wire a;")
# line 5 "INPUT"
    # the if ends here
# line 6 "INPUT"
    # endif
# line 7 "INPUT"
    self.emit(f"wire b{ i };")
