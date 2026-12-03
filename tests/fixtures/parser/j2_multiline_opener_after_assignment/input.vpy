module top;
{% for i in range(2): %}
{%     n = i + 1
    for j in range(n): %}
wire w{{ i }}{{ j }};
{%     endfor %}
wire m{{ i }};
{% endfor %}
endmodule
