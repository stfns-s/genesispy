module top;
{% for i in range(2): %}
{%     with open(__file__) as fh: %}
wire w{{ i }};
{% endfor %}
wire after;
endmodule
