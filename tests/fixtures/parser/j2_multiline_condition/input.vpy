module top;
{% for i in range(2): %}
{%     if (i ==
        0): %}
wire z{{ i }};
{%     endif %}
wire m{{ i }};
{% endfor %}
endmodule
