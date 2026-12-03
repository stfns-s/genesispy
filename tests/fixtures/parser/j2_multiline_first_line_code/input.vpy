module top;
{% for i in range(2): %}
{%     x = (i +
            1) %}
wire a{{ x }};
{% endfor %}
endmodule
