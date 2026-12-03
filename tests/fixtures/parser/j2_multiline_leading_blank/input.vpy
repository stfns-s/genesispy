module top;
{% for i in range(2): %}
{%
    x = i
%}
wire a{{ x }};
{% endfor %}
endmodule
